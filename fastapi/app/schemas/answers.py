from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
from bson import ObjectId
from datetime import date

class Answers(BaseModel):
    id: Optional[ObjectId] = Field(None, alias="_id")  # MongoDB primary key
    db_name: str  # Name of the database (e.g., ASAN, ABC, etc.)
    subject_id: str  # Internal identifier for the patient
    visit_num: Optional[int]  # Number of visits (optional for open DB)
    type: Optional[str]  # Specific test information (optional for ASAN DB)
    age: Optional[date]  # Age or birth date
    sex: Optional[str]  # Gender
    weight: Optional[float]  # Weight in kg
    height: Optional[float]  # Height in cm
    bmi: Optional[float]  # Body Mass Index (weight/height^2)
    edf_path: str  # Path to EDF file on server for algorithm input
    parameter_value: Dict[str, Any]  # Dictionary containing parameter names and their values

    class Config:
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}
