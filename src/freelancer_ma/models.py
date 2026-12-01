"""Pydantic request and response models for freelancer-ma-manager."""

from typing import Literal, Optional

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: Optional[str] = Field(None, description="Email override (defaults to FREELANCER_MA_EMAIL).")
    password: Optional[str] = Field(None, description="Password override (defaults to FREELANCER_MA_PASSWORD).")
    cookies_json: Optional[str] = Field(None, description="Optional JSON string of cookies.")


class MissionSearchRequest(BaseModel):
    category: Optional[str] = Field(None, description="Category slug (e.g. 'developpement', 'ia').")
    search: Optional[str] = Field(None, description="Keyword search query.")
    city: Optional[str] = Field(None, description="City name or slug.")
    work_modes: Optional[list[str]] = Field(None, description="Work mode filters (e.g. ['remote']).")
    skill: Optional[str] = Field(None, description="Skill slug filter.")
    page: int = Field(1, ge=1, description="Starting page number.")
    max_pages: int = Field(1, ge=1, le=10, description="Maximum number of pages to scrape.")


class MissionDetailRequest(BaseModel):
    slug_or_url: str = Field(..., description="Mission slug or full URL.")


class SubmitOfferRequest(BaseModel):
    slug_or_url: str = Field(..., description="Mission slug or full URL.")
    message: str = Field(..., min_length=1, description="Proposal message.")
    price: float = Field(..., gt=0, description="Proposed price.")
    edit_existing: bool = Field(False, description="Edit an already submitted bid if true.")


class FavoriteMissionRequest(BaseModel):
    slug_or_url: str = Field(..., description="Mission slug or full URL.")


class RevealBidPriceRequest(BaseModel):
    slug_or_url: str = Field(..., description="Mission slug or full URL.")
    bid_id: int = Field(..., ge=1, description="Numeric bid ID.")


class SwitchCurrencyRequest(BaseModel):
    currency: Literal["MAD", "EUR", "USD"] = Field(..., description="Target currency code.")


class PublishMissionRequest(BaseModel):
    title: str = Field(..., min_length=3, description="Mission title.")
    description: str = Field(..., min_length=10, description="Mission description.")
    category: Optional[str] = Field(None, description="Optional category slug or ID.")
    budget: Optional[float] = Field(None, gt=0, description="Optional estimated budget.")
    work_mode: Optional[str] = Field(None, description="Optional work mode.")
    city: Optional[str] = Field(None, description="Optional city name.")
    skills: Optional[list[str]] = Field(None, description="Optional list of skills.")
