import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Response, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.auth import CsrfProtectedSession, CurrentSession, Db, _sha256, clear_session_cookie, create_session, hash_password, require_membership, set_session_cookie, verify_password
from app.models import Membership, Organization, Project, User
from app.config import get_settings
from app.schemas import CsrfOutput, LoginInput, MembershipInput, MembershipOutput, MembershipUpdateInput, OrganizationInput, OrganizationOutput, ProjectInput, ProjectOutput, ProjectUpdateInput, RegisterInput, SessionOutput, UserOutput

router = APIRouter(prefix="/api/v1")


def normal_email(value: str) -> str:
    return value.strip().lower()


def member_out(row: Membership) -> MembershipOutput:
    return MembershipOutput(id=row.id, user_id=row.user_id, email=row.user.email, role=row.role, created_at=row.created_at)


def can_manage_role(actor: str, role: str) -> bool:
    return actor == "owner" or (actor == "admin" and role in {"engineer", "reviewer", "client"})


@router.post("/auth/register", response_model=SessionOutput, status_code=201, tags=["auth"])
def register(data: RegisterInput, response: Response, db: Db):
    user = User(id=uuid.uuid4(), email=normal_email(str(data.email)), password_hash=hash_password(data.password))
    db.add(user)
    try:
        db.flush()
        _, token, csrf_token = create_session(db, user)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered") from None
    db.refresh(user)
    set_session_cookie(response, token)
    return SessionOutput(user=user, csrf_token=csrf_token)


@router.post("/auth/login", response_model=SessionOutput, tags=["auth"])
def login(data: LoginInput, response: Response, db: Db):
    user = db.scalar(select(User).where(func.lower(User.email) == normal_email(str(data.email))))
    if user is None or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    _, token, csrf_token = create_session(db, user)
    db.commit()
    set_session_cookie(response, token)
    return SessionOutput(user=user, csrf_token=csrf_token)


@router.post("/auth/logout", status_code=204, tags=["auth"])
def logout(response: Response, context: CsrfProtectedSession, db: Db):
    context.session.revoked_at = datetime.now(timezone.utc)
    db.commit()
    clear_session_cookie(response)


@router.get("/auth/me", response_model=UserOutput, tags=["auth"])
def me(context: CurrentSession):
    return context.user


@router.get("/auth/csrf", response_model=CsrfOutput, tags=["auth"])
def csrf(request: Request, context: CurrentSession, db: Db):
    # Stable per-session token: refreshing in another tab must not invalidate a form.
    verifier = request.cookies[get_settings().session_cookie_name].split(".", 1)[1]
    token = _sha256("csrf:" + verifier)
    context.session.csrf_hash = _sha256(token)
    db.commit()
    return CsrfOutput(csrf_token=token)


@router.post("/organizations", response_model=OrganizationOutput, status_code=201, tags=["organizations"])
def create_organization(data: OrganizationInput, context: CsrfProtectedSession, db: Db):
    org = Organization(id=uuid.uuid4(), name=data.name, slug=data.slug)
    db.add(org)
    db.add(Membership(id=uuid.uuid4(), organization_id=org.id, user_id=context.user.id, role="owner"))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Organization slug already used") from None
    db.refresh(org)
    return org


@router.get("/organizations", response_model=list[OrganizationOutput], tags=["organizations"])
def list_organizations(context: CurrentSession, db: Db):
    return db.scalars(select(Organization).join(Membership).where(Membership.user_id == context.user.id).order_by(Organization.created_at.desc())).all()


@router.get("/organizations/{org_id}/members", response_model=list[MembershipOutput], tags=["organizations"])
def list_members(org_id: uuid.UUID, context: CurrentSession, db: Db):
    require_membership(db, context.user, org_id, {"owner", "admin"})
    return [member_out(row) for row in db.scalars(select(Membership).where(Membership.organization_id == org_id).order_by(Membership.created_at)).all()]


@router.post("/organizations/{org_id}/members", response_model=MembershipOutput, status_code=201, tags=["organizations"])
def add_member(org_id: uuid.UUID, data: MembershipInput, context: CsrfProtectedSession, db: Db):
    actor = require_membership(db, context.user, org_id, {"owner", "admin"})
    if not can_manage_role(actor.role, data.role):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    user = db.scalar(select(User).where(func.lower(User.email) == normal_email(str(data.email))))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    row = Membership(id=uuid.uuid4(), organization_id=org_id, user_id=user.id, role=data.role)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="User is already a member") from None
    db.refresh(row)
    return member_out(row)


@router.patch("/organizations/{org_id}/members/{user_id}", response_model=MembershipOutput, tags=["organizations"])
def update_member(org_id: uuid.UUID, user_id: uuid.UUID, data: MembershipUpdateInput, context: CsrfProtectedSession, db: Db):
    actor = require_membership(db, context.user, org_id, {"owner", "admin"})
    row = db.scalar(select(Membership).where(Membership.organization_id == org_id, Membership.user_id == user_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Membership not found")
    if not can_manage_role(actor.role, row.role) or not can_manage_role(actor.role, data.role):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    row.role = data.role
    db.commit()
    db.refresh(row)
    return member_out(row)


@router.delete("/organizations/{org_id}/members/{user_id}", status_code=204, tags=["organizations"])
def remove_member(org_id: uuid.UUID, user_id: uuid.UUID, context: CsrfProtectedSession, db: Db):
    actor = require_membership(db, context.user, org_id, {"owner", "admin"})
    row = db.scalar(select(Membership).where(Membership.organization_id == org_id, Membership.user_id == user_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Membership not found")
    if not can_manage_role(actor.role, row.role):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    if row.role == "owner" and db.scalar(select(func.count()).select_from(Membership).where(Membership.organization_id == org_id, Membership.role == "owner")) <= 1:
        raise HTTPException(status_code=409, detail="Organization must retain an owner")
    db.delete(row)
    db.commit()


@router.post("/organizations/{org_id}/projects", response_model=ProjectOutput, status_code=201, tags=["projects"])
def create_project(org_id: uuid.UUID, data: ProjectInput, context: CsrfProtectedSession, db: Db):
    require_membership(db, context.user, org_id, {"owner", "admin", "engineer"})
    project = Project(id=uuid.uuid4(), organization_id=org_id, name=data.name, slug=data.slug, description=data.description)
    db.add(project)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Project slug already used within this organization") from None
    db.refresh(project)
    return project


@router.get("/organizations/{org_id}/projects", response_model=list[ProjectOutput], tags=["projects"])
def list_projects(org_id: uuid.UUID, context: CurrentSession, db: Db):
    require_membership(db, context.user, org_id)
    return db.scalars(select(Project).where(Project.organization_id == org_id).order_by(Project.created_at.desc())).all()


@router.get("/organizations/{org_id}/projects/{project_id}", response_model=ProjectOutput, tags=["projects"])
def get_project(org_id: uuid.UUID, project_id: uuid.UUID, context: CurrentSession, db: Db):
    require_membership(db, context.user, org_id)
    project = db.scalar(select(Project).where(Project.organization_id == org_id, Project.id == project_id))
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.patch("/organizations/{org_id}/projects/{project_id}", response_model=ProjectOutput, tags=["projects"])
def update_project(org_id: uuid.UUID, project_id: uuid.UUID, data: ProjectUpdateInput, context: CsrfProtectedSession, db: Db):
    require_membership(db, context.user, org_id, {"owner", "admin", "engineer"})
    project = db.scalar(select(Project).where(Project.organization_id == org_id, Project.id == project_id))
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(project, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Project slug already used within this organization") from None
    db.refresh(project)
    return project
