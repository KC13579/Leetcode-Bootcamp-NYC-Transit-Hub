from fastapi import APIRouter

from backend.app.controllers.dependencies import CommuteDependency
from backend.app.models.itinerary import CommuteCalendar, CommuteRequest

router = APIRouter(prefix="/commutes", tags=["Commutes"])


@router.post("/calendar", response_model=CommuteCalendar)
async def get_calendar(
    body: CommuteRequest, service: CommuteDependency
) -> CommuteCalendar:
    """Show how planned work affects one commute over the next two weeks."""
    return await service.calendar(body)
