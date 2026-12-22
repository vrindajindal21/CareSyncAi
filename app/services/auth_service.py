import bcrypt
from datetime import datetime, timedelta, timezone
from typing import Optional
from jose import JWTError, jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.models import User, PatientProfile, CaregiverRelationship, PermissionLevel, RelationshipStatus

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login")

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))
    except Exception:
        return False

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)

def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise credentials_exception
    return user

def check_patient_access(
    patient_id: str,
    user: User,
    db: Session,
    required_permission: str = "VIEW_ONLY"
) -> PatientProfile:
    """
    Enforces Role-Based Access Control:
    A user can access a patient's records if:
    1. The user owns the patient profile (user.id == patient.user_id)
    2. The user is an active caregiver linked to this patient with the required permission level
    3. The user is a CLINICIAN or ADMIN
    """
    patient = db.query(PatientProfile).filter(PatientProfile.id == patient_id).first()
    if not patient:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient profile not found")

    # If owner of patient profile
    if patient.user_id == user.id:
        return patient

    # If clinician or admin
    if user.role in ["CLINICIAN", "ADMIN"]:
        return patient

    # Check CaregiverRelationship
    relationship = db.query(CaregiverRelationship).filter(
        CaregiverRelationship.patient_id == patient_id,
        CaregiverRelationship.caregiver_user_id == user.id,
        CaregiverRelationship.status == RelationshipStatus.ACTIVE.value
    ).first()

    if not relationship:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: You do not have authorized access to this patient's records."
        )

    if required_permission == "EDIT_APPROVE" and relationship.permission_level != PermissionLevel.EDIT_APPROVE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden: Insufficient permissions. Requires 'EDIT_APPROVE' permission."
        )

    return patient
