from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from bson import ObjectId

class WithdrawalsInfo(BaseModel):
    id: Optional[ObjectId] = Field(None, alias="_id")  # MongoDB primary key
    users_info: Dict[str, Any]                         # Information from the users Collection
    submits_info: List[Dict[str, Any]]                 # List of submit details related to the user
    logs_info: List[Dict[str, Any]]                    # List of logs related to submissions
    notifications_info: List[Dict[str, Any]]           # List of notification logs

    class Config:
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}
