from pydantic import BaseModel, Field
from typing import List, Dict, Optional
from bson import ObjectId

class DBParameters(BaseModel):
    id: Optional[ObjectId] = Field(None, alias="_id")  # MongoDB primary key
    db_name: str  # Name of the database, e.g., ASAN, ABC, APPLES, CFS
    output_parameter_list: List[str]  # List of standardized output parameters
    input_mapping_dict: Dict[str, str]  # Mapping of standardized input parameters to actual channel names

    class Config:
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}
