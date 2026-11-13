import uuid
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.auth import Db, CurrentUser, hash_password, verify_password, issue_access_token, require_membership
from app.models import User, Organization, Membership, Project
from app.schemas import (RegisterInput, LoginInput, TokenOutput, UserOutput, OrganizationInput,
                         OrganizationOutput, ProjectInput, ProjectOutput)

router = APIRouter(prefix="/api/v1")

@router.post("/auth/register", response_model=UserOutput, status_code=201, tags=["auth"])
def register(data: RegisterInput, db: Db):
    email = data.email.lower()
    user = User(id=uuid.uuid4(), email=email, password_hash=hash_password(data.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Email already registered") from None
    db.refresh(user)
    return user

@router.post("/auth/login", response_model=TokenOutput, tags=["auth"])
def login(data: LoginInput, db: Db):
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if user is None or not verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    return TokenOutput(access_token=issue_access_token(user.id))

@router.get("/auth/me", response_model=UserOutput, tags=["auth"])
def me(user: CurrentUser):
    return user

@router.post("/organizations", response_model=OrganizationOutput, status_code=201, tags=["organizations"])
def create_organization(data: OrganizationInput, db: Db, user: CurrentUser):
    org = Organization(id=uuid.uuid4(), name=data.name.strip(), slug=data.slug)
    db.add(org)
    db.add(Membership(id=uuid.uuid4(), organization_id=org.id, user_id=user.id, role="owner"))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Organization slug already used") from None
    db.refresh(org)
    return org

@router.get("/organizations", response_model=list[OrganizationOutput], tags=["organizations"])
def list_organizations(db: Db, user: CurrentUser):
    return db.scalars(select(Organization).join(Membership, Membership.organization_id == Organization.id)
                      .where(Membership.user_id == user.id).order_by(Organization.created_at.desc())).all()

@router.post("/organizations/{org_id}/projects", response_model=ProjectOutput, status_code=201, tags=["projects"])
def create_project(org_id: uuid.UUID, data: ProjectInput, db: Db, user: CurrentUser):
    require_membership(db, user, org_id, {"owner", "admin", "engineer"})
    project = Project(id=uuid.uuid4(), organization_id=org_id, name=data.name.strip(), slug=data.slug, description=data.description)
    db.add(project)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Project slug already used within this organization") from None
    db.refresh(project)
    return project

@router.get("/organizations/{org_id}/projects", response_model=list[ProjectOutput], tags=["projects"])
def list_projects(org_id: uuid.UUID, db: Db, user: CurrentUser):
    require_membership(db, user, org_id)
    return db.scalars(select(Project).where(Project.organization_id == org_id).order_by(Project.created_at.desc())).all()
