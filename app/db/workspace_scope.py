from uuid import UUID

from sqlalchemy import event, or_
from sqlalchemy.orm import Session, with_loader_criteria

from app.db.base_class import WorkspaceScopedMixin, WorkspaceVisibleMixin


WORKSPACE_ID_KEY = "workspace_id"
INCLUDE_ALL_WORKSPACES = "include_all_workspaces"
ALLOW_GLOBAL_DEFAULT_WRITES = "allow_global_default_writes"


def set_session_workspace(db: Session, workspace_id: UUID) -> None:
    existing = db.info.get(WORKSPACE_ID_KEY)
    if existing is not None and existing != workspace_id:
        raise RuntimeError("同一数据库会话不能切换工作空间。")
    db.info[WORKSPACE_ID_KEY] = workspace_id


def get_session_workspace(db: Session) -> UUID:
    workspace_id = db.info.get(WORKSPACE_ID_KEY)
    if workspace_id is None:
        raise RuntimeError("当前数据库会话尚未设置工作空间。")
    return workspace_id


@event.listens_for(Session, "do_orm_execute")
def _scope_workspace_queries(execute_state) -> None:
    if not execute_state.is_select:
        return
    if execute_state.execution_options.get(INCLUDE_ALL_WORKSPACES):
        return
    workspace_id = execute_state.session.info.get(WORKSPACE_ID_KEY)
    if workspace_id is None:
        return
    execute_state.statement = execute_state.statement.options(
        with_loader_criteria(
            WorkspaceScopedMixin,
            lambda model: model.workspace_id == workspace_id,
            include_aliases=True,
        ),
        with_loader_criteria(
            WorkspaceVisibleMixin,
            lambda model: or_(
                model.is_global_default.is_(True),
                model.workspace_id == workspace_id,
            ),
            include_aliases=True,
        ),
    )


@event.listens_for(Session, "before_flush")
def _enforce_workspace_writes(session: Session, flush_context, instances) -> None:
    workspace_id = session.info.get(WORKSPACE_ID_KEY)
    scoped_objects = [
        item
        for item in (*session.new, *session.dirty, *session.deleted)
        if isinstance(item, WorkspaceScopedMixin)
    ]
    visible_objects = [
        item
        for item in (*session.new, *session.dirty, *session.deleted)
        if isinstance(item, WorkspaceVisibleMixin)
    ]
    if not scoped_objects and not visible_objects:
        return
    if workspace_id is None:
        global_write_only = (
            not scoped_objects
            and bool(visible_objects)
            and session.info.get(ALLOW_GLOBAL_DEFAULT_WRITES)
            and all(
                bool(getattr(item, "is_global_default", False))
                for item in visible_objects
            )
        )
        if not global_write_only:
            raise RuntimeError("写入工作空间数据前必须设置当前工作空间。")
    for item in scoped_objects:
        item_workspace_id = getattr(item, "workspace_id", None)
        if item in session.new and item_workspace_id is None:
            item.workspace_id = workspace_id
            continue
        if item_workspace_id != workspace_id:
            raise RuntimeError("禁止跨工作空间写入或删除数据。")

    for item in visible_objects:
        is_global_default = bool(getattr(item, "is_global_default", False))
        item_workspace_id = getattr(item, "workspace_id", None)
        if is_global_default:
            if not session.info.get(ALLOW_GLOBAL_DEFAULT_WRITES):
                raise RuntimeError("平台默认知识只能由平台维护流程写入。")
            if item_workspace_id is not None:
                raise RuntimeError("平台默认知识不能归属于单个工作空间。")
            continue
        if item in session.new and item_workspace_id is None:
            item.workspace_id = workspace_id
            continue
        if item_workspace_id != workspace_id:
            raise RuntimeError("禁止跨工作空间修改知识数据。")
