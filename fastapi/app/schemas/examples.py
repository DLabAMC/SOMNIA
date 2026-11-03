# FastAPI DOCS를 위한 예시를 적는 곳
# 각 API 정의  responses=**에 적을 것
# 네이밍룰 : 함수명대문자_EX

# description
# 200 : "description": "Successful Response"
# 400 : "description": "Validation Failed"
# 422 : "description": "Unprocessable Entity"
# 409 : "description": "Conflict"
# 500 : "description": "Internal Server Error"
# 나머지는 docs 등 참고해서 API랑 맞춰서 작성 (500 내용은 대부분 동일할 것)

CHECK_ID_AVAILABILITY_EX = {
    200: {
        "description": "Successful Response",
        "content": {
            "application/json": {
                "example": {
                    "status": 200,
                    "message": "OK",
                    "data": None
                }
            }
        }
    },
    400: {
        "description": "Validation Failed",
        "content": {
            "application/json": {
                "example": {
                    "status": 400,
                    "message": "The login_id Validation Failed",
                    "error": {
                        "code": "MISSING_REQUIRED_FIELDS",
                        "message": "The login_id field is missing.",
                        "details": {
                            "missing_fields": ["login_id"]
                        }
                    }
                }
            }
        }
    },
    422: {
        "description": "Unprocessable Entity",
        "content": {
            "application/json": {
                "example": {
                    "status": 422,
                    "message": "The login_id Validaion Failed",
                    "error": {
                        "code": "INVALID_FORMAT",
                        "message": "login_id must be between 5 and 20 characters, and contain only letters and numbers."
                    }
                }
            }
        }
    },
    409: {
        "description": "Conflict",
        "content": {
            "application/json": {
                "example": {
                    "status": 409,
                    "message": "login_id Conflict",
                    "error": {
                        "code": "ALREADY_EXISTS",
                        "message": "The login_id already exists."
                    }
                }
            }
        }
    },
    500: {
        "description": "Internal Server Error",
        "content": {
            "application/json": {
                "example": {
                    "status": 500,
                    "message": "An error occurred",
                    "error": {
                        "code": "500",
                        "message": "Exception",
                        "details": "str(e)"
                    }
                }
            }
        }
    }
}

CHECK_TEL_AVAILABILITY_EX = {
    200: {
        "description": "Successful Response",
        "content": {
            "application/json": {
                "example": {
                    "status": 200,
                    "message": "OK",
                    "data": None
                }
            }
        }
    },
    400: {
        "description": "Validation Failed",
        "content": {
            "application/json": {
                "example": {
                    "status": 400,
                    "message": "phone_number Validation Failed",
                    "error": {
                        "code": "MISSING_REQUIRED_FIELDS",
                        "message": "The phone_number field is missing.",
                        "details": {
                            "missing_fields": ["phone_number"]
                        }
                    }
                }
            }
        }
    },
    422: {
        "description": "Unprocessable Entity",
        "content": {
            "application/json": {
                "example": {
                    "status": 422,
                    "message": "phone_number Validaion Failed",
                    "error": {
                        "code": "INVALID_FORMAT",
                        "message": "The phone_number must be exactly 11 digits."
                    }
                }
            }
        }
    },
    409: {
        "description": "Conflict",
        "content": {
            "application/json": {
                "example": {
                    "status": 409,
                    "message": "phone_number Conflict",
                    "error": {
                        "code": "ALREADY_EXISTS",
                        "message": "The phone_number already exists."
                    }
                }
            }
        }
    },
    500: {
        "description": "Internal Server Error",
        "content": {
            "application/json": {
                "example": {
                    "status": 500,
                    "message": "An error occurred",
                    "error": {
                        "code": "500",
                        "message": "Exception",
                        "details": "str(e)"
                    }
                }
            }
        }
    }
}
