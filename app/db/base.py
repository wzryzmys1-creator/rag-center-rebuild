from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """所有模型的父类；Alembic 靠 Base.metadata 对比数据库结构。"""
