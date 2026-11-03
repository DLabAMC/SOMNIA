from pydantic import BaseModel, Field
from typing import Optional, List
from bson import ObjectId

class Metrics(BaseModel):
    id: Optional[ObjectId] = Field(None, alias="_id")  # MongoDB primary key
    parameter_name: str  # Name of the parameter, e.g., "trt", "tst"
    parameter_type: str  # Data type for metric calculation, e.g., "float"
    evaluation_function: List[str]  # List of evaluation functions

    class Config:
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}
