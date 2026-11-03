from pydantic import BaseModel, Field
from typing import Optional, Union
from datetime import datetime
from bson import ObjectId

class Notification(BaseModel):
    id: Optional[ObjectId] = Field(None, alias="_id")     # MongoDB primary key
    from_id: Union[str, None]                             # ID of the sender (either a system identifier "SYS" or login_id from admins)
    to_id: str                                            # ID of the recipient (login_id from either users or admins)
    message: str                                          # Notification message content
    status: int                                           # Notification read status (1 for read, 0 for unread)
    sent_time: datetime                                   # Time when the notification was sent
    read_time: Optional[datetime] = None                  # Time when the notification was read (optional)

    class Config:
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}


# 알림 전송 모델
class NotificationRequest(BaseModel):
    from_id: str = Field(..., min_length=2, max_length=50, description="알림을 보내는 admin ID")
    to_id: str = Field(..., min_length=2, max_length=50, description="알림을 받을 user ID")
    message: str = Field(..., min_length=2, max_length=100, description="알림 메시지")