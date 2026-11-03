from pydantic import BaseModel, Field
from typing import List, Optional
from bson import ObjectId

class ParameterNames(BaseModel):
    id: Optional[ObjectId] = Field(None, alias="_id")
    input_name_list: List[str]
    output_name_list: List[str]

    class Config:
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}
