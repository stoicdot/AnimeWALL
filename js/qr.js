/**
 * AnimeWall — Local Zero-Network ISO/IEC 18004 QR Code SVG Generator
 * Renders otpauth:// provisioning URIs strictly inside the browser DOM
 * so TOTP secrets never leave the client via third-party QR image URLs.
 */

/* eslint-disable no-unused-vars */
const AnimeWallQR = (function () {
  'use strict';

  // GF(256) with primitive polynomial 0x11d
  const EXP = new Uint8Array(512);
  const LOG = new Uint8Array(256);
  (function initGaloisTables() {
    let x = 1;
    for (let i = 0; i < 255; i += 1) {
      EXP[i] = x;
      LOG[x] = i;
      x <<= 1;
      if (x & 0x100) {
        x ^= 0x11d;
      }
    }
    for (let i = 255; i < 512; i += 1) {
      EXP[i] = EXP[i - 255];
    }
  })();

  function gfMul(a, b) {
    if (a === 0 || b === 0) return 0;
    return EXP[LOG[a] + LOG[b]];
  }

  function rsGeneratorPoly(degree) {
    let poly = [1];
    for (let i = 0; i < degree; i += 1) {
      const next = new Array(poly.length + 1).fill(0);
      const root = EXP[i];
      for (let j = 0; j < poly.length; j += 1) {
        next[j] ^= poly[j];
        next[j + 1] ^= gfMul(poly[j], root);
      }
      poly = next;
    }
    return poly;
  }

  function rsComputeRemainder(data, ecCount) {
    const gen = rsGeneratorPoly(ecCount);
    const buf = new Uint8Array(data.length + ecCount);
    buf.set(data, 0);
    for (let i = 0; i < data.length; i += 1) {
      const coef = buf[i];
      if (coef !== 0) {
        for (let j = 0; j < gen.length; j += 1) {
          buf[i + j] ^= gfMul(gen[j], coef);
        }
      }
    }
    return Array.from(buf.slice(data.length));
  }

  // Error Correction Level M specification for Versions 1..14
  // [totalCodewords, ecPerBlock, numBlocksGroup1, dataPerBlockG1, numBlocksGroup2, dataPerBlockG2]
  const EC_M_SPECS = {
    1:  [26,   10, 1, 16, 0, 0],
    2:  [44,   16, 1, 28, 0, 0],
    3:  [70,   26, 1, 44, 0, 0],
    4:  [100,  18, 2, 32, 0, 0],
    5:  [134,  24, 2, 43, 0, 0],
    6:  [172,  16, 4, 27, 0, 0],
    7:  [196,  18, 4, 31, 0, 0],
    8:  [242,  22, 2, 38, 2, 39],
    9:  [292,  22, 3, 36, 2, 37],
    10: [346,  26, 4, 43, 1, 44],
    11: [404,  30, 1, 50, 4, 51],
    12: [466,  22, 6, 36, 2, 37],
    13: [532,  22, 8, 37, 1, 38],
    14: [581,  24, 4, 40, 5, 41],
  };

  const ALIGNMENT_CENTERS = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 28, 50],
    11: [6, 30, 54],
    12: [6, 32, 58],
    13: [6, 34, 62],
    14: [6, 26, 46, 66],
  };

  function encodeUtf8Bytes(text) {
    if (typeof TextEncoder !== 'undefined') {
      return Array.from(new TextEncoder().encode(String(text)));
    }
    const utf8 = unescape(encodeURIComponent(String(text)));
    const bytes = [];
    for (let i = 0; i < utf8.length; i += 1) {
      bytes.push(utf8.charCodeAt(i));
    }
    return bytes;
  }

  function selectVersion(byteLength) {
    for (let v = 1; v <= 14; v += 1) {
      const spec = EC_M_SPECS[v];
      const totalDataBytes = spec[2] * spec[3] + spec[4] * spec[5];
      const countBits = v <= 9 ? 8 : 16;
      const totalDataBits = totalDataBytes * 8;
      if (4 + countBits + byteLength * 8 <= totalDataBits) {
        return v;
      }
    }
    throw new Error('QR payload exceeds supported length.');
  }

  function buildDataCodewords(bytes, version) {
    const spec = EC_M_SPECS[version];
    const totalDataBytes = spec[2] * spec[3] + spec[4] * spec[5];
    const totalDataBits = totalDataBytes * 8;
    const bits = [];

    function pushBits(value, width) {
      for (let i = width - 1; i >= 0; i -= 1) {
        bits.push((value >>> i) & 1);
      }
    }

    // Mode 0100 (Byte), char count, payload bytes
    pushBits(0b0100, 4);
    pushBits(bytes.length, version <= 9 ? 8 : 16);
    for (let i = 0; i < bytes.length; i += 1) {
      pushBits(bytes[i], 8);
    }

    // Terminator up to 4 zeros
    const remaining = totalDataBits - bits.length;
    pushBits(0, Math.min(4, Math.max(0, remaining)));
    while (bits.length % 8 !== 0) {
      bits.push(0);
    }

    const codewords = [];
    for (let i = 0; i < bits.length; i += 8) {
      let byte = 0;
      for (let b = 0; b < 8; b += 1) {
        byte = (byte << 1) | bits[i + b];
      }
      codewords.push(byte);
    }

    let padToggle = true;
    while (codewords.length < totalDataBytes) {
      codewords.push(padToggle ? 0xec : 0x11);
      padToggle = !padToggle;
    }

    // Split into RS blocks & interleave
    const [, ecPerBlock, g1Count, g1Size, g2Count, g2Size] = spec;
    const dataBlocks = [];
    const ecBlocks = [];
    let offset = 0;

    for (let b = 0; b < g1Count; b += 1) {
      const slice = codewords.slice(offset, offset + g1Size);
      offset += g1Size;
      dataBlocks.push(slice);
      ecBlocks.push(rsComputeRemainder(slice, ecPerBlock));
    }
    for (let b = 0; b < g2Count; b += 1) {
      const slice = codewords.slice(offset, offset + g2Size);
      offset += g2Size;
      dataBlocks.push(slice);
      ecBlocks.push(rsComputeRemainder(slice, ecPerBlock));
    }

    const finalBytes = [];
    const maxDataLen = Math.max(g1Size, g2Size);
    for (let i = 0; i < maxDataLen; i += 1) {
      for (let b = 0; b < dataBlocks.length; b += 1) {
        if (i < dataBlocks[b].length) finalBytes.push(dataBlocks[b][i]);
      }
    }
    for (let i = 0; i < ecPerBlock; i += 1) {
      for (let b = 0; b < ecBlocks.length; b += 1) {
        finalBytes.push(ecBlocks[b][i]);
      }
    }
    return finalBytes;
  }

  function createEmptyMatrix(size) {
    const modules = Array.from({ length: size }, () => new Uint8Array(size));
    const isFunc = Array.from({ length: size }, () => new Uint8Array(size));
    return { size, modules, isFunc };
  }

  function setFunc(grid, r, c, dark) {
    if (r >= 0 && r < grid.size && c >= 0 && c < grid.size) {
      grid.modules[r][c] = dark ? 1 : 0;
      grid.isFunc[r][c] = 1;
    }
  }

  function drawFinder(grid, top, left) {
    for (let dr = -1; dr <= 7; dr += 1) {
      for (let dc = -1; dc <= 7; dc += 1) {
        const r = top + dr;
        const c = left + dc;
        if (r < 0 || r >= grid.size || c < 0 || c >= grid.size) continue;
        const inOuter = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6 &&
          (dr === 0 || dr === 6 || dc === 0 || dc === 6);
        const inInner = dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4;
        setFunc(grid, r, c, inOuter || inInner);
      }
    }
  }

  function drawAlignment(grid, centerR, centerC) {
    for (let dr = -2; dr <= 2; dr += 1) {
      for (let dc = -2; dc <= 2; dc += 1) {
        const dist = Math.max(Math.abs(dr), Math.abs(dc));
        setFunc(grid, centerR + dr, centerC + dc, dist !== 1);
      }
    }
  }

  function drawFunctionPatterns(grid, version) {
    const n = grid.size;
    drawFinder(grid, 0, 0);
    drawFinder(grid, 0, n - 7);
    drawFinder(grid, n - 7, 0);

    // Alignment patterns
    const centers = ALIGNMENT_CENTERS[version] || [];
    for (let i = 0; i < centers.length; i += 1) {
      for (let j = 0; j < centers.length; j += 1) {
        const cr = centers[i];
        const cc = centers[j];
        const nearTopLeft = cr <= 8 && cc <= 8;
        const nearTopRight = cr <= 8 && cc >= n - 9;
        const nearBottomLeft = cr >= n - 9 && cc <= 8;
        if (!nearTopLeft && !nearTopRight && !nearBottomLeft) {
          drawAlignment(grid, cr, cc);
        }
      }
    }

    // Timing patterns
    for (let i = 8; i < n - 8; i += 1) {
      if (!grid.isFunc[6][i]) setFunc(grid, 6, i, i % 2 === 0);
      if (!grid.isFunc[i][6]) setFunc(grid, i, 6, i % 2 === 0);
    }

    // Dark module + reserve format areas
    setFunc(grid, n - 8, 8, true);
    for (let i = 0; i < 9; i += 1) {
      if (!grid.isFunc[8][i]) setFunc(grid, 8, i, false);
      if (!grid.isFunc[i][8]) setFunc(grid, i, 8, false);
    }
    for (let i = n - 8; i < n; i += 1) {
      if (!grid.isFunc[8][i]) setFunc(grid, 8, i, false);
      if (!grid.isFunc[i][8]) setFunc(grid, i, 8, false);
    }

    // Version info for >= 7
    if (version >= 7) {
      let rem = version;
      for (let i = 0; i < 12; i += 1) {
        rem = (rem << 1) ^ (((rem >>> 11) & 1) * 0x1f25);
      }
      const bits = (version << 12) | rem;
      for (let i = 0; i < 18; i += 1) {
        const dark = ((bits >>> i) & 1) === 1;
        const a = n - 11 + (i % 3);
        const b = Math.floor(i / 3);
        setFunc(grid, a, b, dark);
        setFunc(grid, b, a, dark);
      }
    }
  }

  function placeCodewords(grid, codewords) {
    const n = grid.size;
    let bitIdx = 0;
    const totalBits = codewords.length * 8;
    let upward = true;

    for (let right = n - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      for (let step = 0; step < n; step += 1) {
        const r = upward ? (n - 1 - step) : step;
        for (let lr = 0; lr < 2; lr += 1) {
          const c = right - lr;
          if (!grid.isFunc[r][c]) {
            let dark = 0;
            if (bitIdx < totalBits) {
              dark = (codewords[bitIdx >>> 3] >>> (7 - (bitIdx & 7))) & 1;
              bitIdx += 1;
            }
            grid.modules[r][c] = dark;
          }
        }
      }
      upward = !upward;
    }
  }

  function maskBit(maskPattern, r, c) {
    switch (maskPattern) {
      case 0: return ((r + c) % 2) === 0;
      case 1: return (r % 2) === 0;
      case 2: return (c % 3) === 0;
      case 3: return ((r + c) % 3) === 0;
      case 4: return ((Math.floor(r / 2) + Math.floor(c / 3)) % 2) === 0;
      case 5: return (((r * c) % 2) + ((r * c) % 3)) === 0;
      case 6: return ((((r * c) % 2) + ((r * c) % 3)) % 2) === 0;
      case 7: return ((((r + c) % 2) + ((r * c) % 3)) % 2) === 0;
      default: return false;
    }
  }

  function writeFormatBits(grid, maskPattern) {
    // EC Level M = 00 -> 5-bit value = (0b00 << 3) | maskPattern
    const ecBits = 0b00;
    const data = (ecBits << 3) | maskPattern;
    let rem = data;
    for (let i = 0; i < 10; i += 1) {
      rem = (rem << 1) ^ (((rem >>> 9) & 1) * 0x537);
    }
    const format = ((data << 10) | rem) ^ 0x5412;
    const n = grid.size;

    for (let i = 0; i <= 5; i += 1) grid.modules[8][i] = (format >>> i) & 1;
    grid.modules[8][7] = (format >>> 6) & 1;
    grid.modules[8][8] = (format >>> 7) & 1;
    grid.modules[7][8] = (format >>> 8) & 1;
    for (let i = 9; i < 15; i += 1) grid.modules[14 - i][8] = (format >>> i) & 1;

    for (let i = 0; i < 8; i += 1) grid.modules[n - 1 - i][8] = (format >>> i) & 1;
    for (let i = 8; i < 15; i += 1) grid.modules[8][n - 15 + i] = (format >>> i) & 1;
  }

  function penaltyScore(grid) {
    const n = grid.size;
    let score = 0;

    // Rule 1: adjacent modules in row/col
    for (let r = 0; r < n; r += 1) {
      let runColor = grid.modules[r][0];
      let runLen = 1;
      for (let c = 1; c < n; c += 1) {
        if (grid.modules[r][c] === runColor) {
          runLen += 1;
          if (runLen === 5) score += 3;
          else if (runLen > 5) score += 1;
        } else {
          runColor = grid.modules[r][c];
          runLen = 1;
        }
      }
    }
    for (let c = 0; c < n; c += 1) {
      let runColor = grid.modules[0][c];
      let runLen = 1;
      for (let r = 1; r < n; r += 1) {
        if (grid.modules[r][c] === runColor) {
          runLen += 1;
          if (runLen === 5) score += 3;
          else if (runLen > 5) score += 1;
        } else {
          runColor = grid.modules[r][c];
          runLen = 1;
        }
      }
    }

    // Rule 2: 2x2 blocks
    for (let r = 0; r < n - 1; r += 1) {
      for (let c = 0; c < n - 1; c += 1) {
        const v = grid.modules[r][c];
        if (v === grid.modules[r][c + 1] && v === grid.modules[r + 1][c] && v === grid.modules[r + 1][c + 1]) {
          score += 3;
        }
      }
    }

    // Rule 4: dark ratio
    let darkCount = 0;
    for (let r = 0; r < n; r += 1) {
      for (let c = 0; c < n; c += 1) {
        darkCount += grid.modules[r][c];
      }
    }
    const percent = (darkCount * 100) / (n * n);
    score += Math.floor(Math.abs(percent - 50) / 5) * 10;
    return score;
  }

  function encodeMatrix(text) {
    const bytes = encodeUtf8Bytes(text);
    const version = selectVersion(bytes.length);
    const codewords = buildDataCodewords(bytes, version);
    const size = version * 4 + 17;

    let bestGrid = null;
    let bestScore = Infinity;

    for (let mask = 0; mask < 8; mask += 1) {
      const grid = createEmptyMatrix(size);
      drawFunctionPatterns(grid, version);
      placeCodewords(grid, codewords);
      for (let r = 0; r < size; r += 1) {
        for (let c = 0; c < size; c += 1) {
          if (!grid.isFunc[r][c] && maskBit(mask, r, c)) {
            grid.modules[r][c] ^= 1;
          }
        }
      }
      writeFormatBits(grid, mask);
      const score = penaltyScore(grid);
      if (score < bestScore) {
        bestScore = score;
        bestGrid = grid;
      }
    }

    return bestGrid.modules.map((row) => Array.from(row));
  }

  function renderSvg(text, options) {
    const opts = options || {};
    const sizePx = typeof opts.size === 'number' ? opts.size : 176;
    const quiet = typeof opts.quietZone === 'number' ? opts.quietZone : 4;
    const matrix = encodeMatrix(text);
    const dim = matrix.length;
    const total = dim + quiet * 2;
    const ns = 'http://www.w3.org/2000/svg';

    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', `0 0 ${total} ${total}`);
    svg.setAttribute('width', String(sizePx));
    svg.setAttribute('height', String(sizePx));
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', 'Authenticator QR code');
    svg.style.display = 'block';
    svg.style.background = '#ffffff';
    svg.style.borderRadius = '6px';

    let d = '';
    for (let r = 0; r < dim; r += 1) {
      for (let c = 0; c < dim; c += 1) {
        if (matrix[r][c]) {
          d += `M${c + quiet},${r + quiet}h1v1h-1z`;
        }
      }
    }

    const path = document.createElementNS(ns, 'path');
    path.setAttribute('d', d);
    path.setAttribute('fill', '#111111');
    svg.appendChild(path);
    return svg;
  }

  return {
    encodeMatrix: encodeMatrix,
    renderSvg: renderSvg,
  };
})();
