from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Text, Float, ForeignKey, DateTime, JSON
from sqlalchemy.orm import relationship
from .database import Base
def now(): return datetime.now(timezone.utc)
class User(Base):
 __tablename__='users'
 id=Column(Integer,primary_key=True); name=Column(String(100),nullable=False); email=Column(String(254),unique=True,index=True,nullable=False); hashed_password=Column(String,nullable=False); created_at=Column(DateTime,default=now)
class Incident(Base):
 __tablename__='incidents'
 id=Column(Integer,primary_key=True); user_id=Column(Integer,ForeignKey('users.id'),index=True,nullable=False); title=Column(String(200),nullable=False); description=Column(Text,nullable=False); affected_system=Column(String(200),default=''); environment=Column(String(20),nullable=False); reporter=Column(String(200),default=''); predicted_category=Column(String(30)); category_confidence=Column(Float); predicted_priority=Column(String(2)); priority_confidence=Column(Float); status=Column(String(20),default='Open'); created_at=Column(DateTime,default=now); updated_at=Column(DateTime,default=now,onupdate=now)
 analyses=relationship('AIAnalysis',cascade='all, delete-orphan',order_by='AIAnalysis.id')
class AIAnalysis(Base):
 __tablename__='ai_analyses'
 id=Column(Integer,primary_key=True); incident_id=Column(Integer,ForeignKey('incidents.id'),nullable=False,index=True); incident_summary=Column(Text); possible_root_cause=Column(Text); impact_analysis=Column(Text); troubleshooting_steps=Column(JSON); recommended_team=Column(String); disclaimer=Column(Text); analysis_status=Column(String); created_at=Column(DateTime,default=now)

class RevokedToken(Base):
 __tablename__='revoked_tokens'
 jti=Column(String,primary_key=True); expires_at=Column(DateTime,nullable=False)
