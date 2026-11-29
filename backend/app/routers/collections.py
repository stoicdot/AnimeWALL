"""Public curated collections endpoints."""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.schemas.collection import CollectionDetailResponse, CollectionListResponse
from app.services.collections import get_public_collection, list_public_collections

router = APIRouter(prefix="/collections", tags=["Collections"])


@router.get("", response_model=CollectionListResponse, summary="List active collections")
async def get_collections(session: AsyncSession = Depends(get_db)) -> CollectionListResponse:
    return CollectionListResponse(data=await list_public_collections(session))


@router.get("/{slug}", response_model=CollectionDetailResponse, summary="Get a collection and its wallpapers")
async def get_collection(slug: str, session: AsyncSession = Depends(get_db)) -> CollectionDetailResponse:
    return CollectionDetailResponse(data=await get_public_collection(session, slug))
