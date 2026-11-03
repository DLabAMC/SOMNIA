from pydantic import BaseModel, Field, EmailStr
from typing import Optional, List, Dict
from datetime import datetime
from bson import ObjectId

class PerformanceResult(BaseModel):
    ttest: Optional[float]
    rmse: Optional[float]

class SubmitList(BaseModel):
    submit_num: str # Submission identifier like S241022001
    submit_time: datetime
    client_name: str
    submit_title: str
    submit_description: str
    selected_power: float
    input_user_parameters: List[str]
    output_user_parameters: List[str]
    submit_path: str
    performance_result_bmi_plot: Dict[str, str]  # Key-value for plot paths
    performance_result_age_plot: Dict[str, str]  # Key-value for plot paths
    performance_result: Dict[str, Dict[str, PerformanceResult]]  # Nested structure for subgroups
    progress_status: int  # 0: error, 1: in progress, 2: complete

class Submit(BaseModel):
    id: Optional[ObjectId] = Field(None, alias="_id")  # MongoDB primary key
    user_id: str  # Corresponds to users Collection login_id
    submit_list: List[SubmitList]
    
    class Config:
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}
