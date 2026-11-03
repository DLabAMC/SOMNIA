from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Union
from datetime import datetime
from bson import ObjectId

class TotalSummaries(BaseModel):
    total_sample_size: int
    male_ratio: float
    female_ratio: float
    age_avg: float
    age_std: float
    bmi_avg: float
    bmi_std: float

class GroupSummaries(BaseModel):
    obese: Optional[TotalSummaries]
    not_obese: Optional[TotalSummaries]

class ParameterValue(BaseModel):
    edf_file: str
    model_outputs: Dict[str, Union[int, float]]  # example: {'s1': 22, 's2': 23}

class StatusLog(BaseModel):
    timestamp: datetime
    status: str  # e.g., in-progress, completed
    message: str

class LogEntry(BaseModel):
    submit_num: str  # Submit number from submits Collection submit_list.submit_num
    total_summaries: TotalSummaries
    group_summaries: GroupSummaries
    parameter_value: List[ParameterValue]
    status_log: List[StatusLog]

class Logs(BaseModel):
    id: Optional[ObjectId] = Field(None, alias="_id")  # MongoDB primary key
    submits_id: ObjectId  # Reference to submits Collection ObjectId
    user_id: str  # Corresponds to the login_id in users Collection
    log_list: List[LogEntry]
    total_logs: Optional[int]  # Expected total logs count (optional)

    class Config:
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}
