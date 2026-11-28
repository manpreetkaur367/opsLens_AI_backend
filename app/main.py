import os, secrets, hashlib, hmac, base64, json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from dotenv import dotenv_values
for key, value in dotenv_values(Path(__file__).resolve().parents[1] / ".env").items():
 if value is not None and not key.startswith("GEMINI_"):
  os.environ.setdefault(key, value)
from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator, ValidationError
from sqlalchemy.orm import Session
from sqlalchemy import func, or_
from jose import jwt, JWTError
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from .database import Base, engine, get_db
from .models import User, Incident, AIAnalysis, RevokedToken
from .ml.predict import predict
from .llm.gemini_service import analyze
from .incident_validation import valid_title, valid_description, valid_system, TITLE_ERROR, DESCRIPTION_ERROR, SYSTEM_ERROR, INSUFFICIENT
Base.metadata.create_all(bind=engine)
app=FastAPI(title='OpsLens AI API')
configured_origins = [origin.strip() for origin in os.getenv('CORS_ORIGINS', 'http://localhost:5173').split(',') if origin.strip()]
production_origins = ['https://ops-lens-ai-frontend.vercel.app', 'https://opslensai.vercel.app']
app.add_middleware(CORSMiddleware,allow_origins=list(dict.fromkeys(configured_origins + production_origins)),allow_credentials=True,allow_methods=['*'],allow_headers=['*'])
def signing_secret():
 configured = os.getenv('JWT_SECRET', '').strip()
 if configured and configured != 'replace-with-a-long-random-secret':
  return configured
 # Serialize first-time creation across local workers.
 import fcntl
 path = Path(__file__).resolve().parents[1] / '.jwt_secret'
 fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
 with os.fdopen(fd, 'r+') as f:
  fcntl.flock(f, fcntl.LOCK_EX)
  secret = f.read().strip()
  if not secret:
   secret = secrets.token_urlsafe(48)
   f.write(secret)
   f.flush()
  return secret
SECRET=signing_secret()
security=HTTPBearer(auto_error=False)
def password_hash(p,salt=None):
 salt=salt or secrets.token_hex(16); key=hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(salt),310000); return salt+'$'+base64.b64encode(key).decode()
def verify(p,stored):
 try: return hmac.compare_digest(password_hash(p,stored.split('$')[0]),stored)
 except (ValueError,IndexError): return False
class Register(BaseModel):
 name:str=Field(min_length=1,max_length=100); email:str=Field(min_length=3,max_length=254); password:str=Field(min_length=8,max_length=256)
 @field_validator('name','email')
 @classmethod
 def clean(cls,v):
  v=v.strip()
  if not v: raise ValueError('Must not be blank')
  return v
 @field_validator('email')
 @classmethod
 def email_format(cls,v):
  if '@' not in v or '.' not in v.split('@')[-1]: raise ValueError('Enter a valid email')
  return v.lower()
class Login(BaseModel): email:str; password:str
class IncidentCreate(BaseModel):
 title:str=Field(min_length=1,max_length=200); description:str=Field(min_length=1,max_length=5000); affected_system:str=Field(default='',max_length=200); environment:Literal['Development','Testing','Production']='Production'; reporter:str=Field(default='',max_length=200)
 @field_validator('title')
 @classmethod
 def title_valid(cls,v):
  if not valid_title(v): raise ValueError(TITLE_ERROR)
  return v.strip()
 @field_validator('description')
 @classmethod
 def description_valid(cls,v):
  if not valid_description(v): raise ValueError(DESCRIPTION_ERROR)
  return v.strip()
 @field_validator('affected_system')
 @classmethod
 def system_valid(cls,v):
  if not valid_system(v): raise ValueError(SYSTEM_ERROR)
  return v.strip()
class Status(BaseModel): status:Literal['Open','In Progress','Resolved']
def current(credentials:HTTPAuthorizationCredentials=Depends(security),db:Session=Depends(get_db)):
 if not credentials: raise HTTPException(401,'Authentication required')
 try:
  payload=jwt.decode(credentials.credentials,SECRET,algorithms=['HS256']); uid=int(payload['sub'])
  if db.get(RevokedToken,payload['jti']): raise HTTPException(401,'Session has been signed out')
 except (JWTError,ValueError,KeyError): raise HTTPException(401,'Invalid or expired session')
 u=db.get(User,uid)
 if not u: raise HTTPException(401,'Invalid session')
 return u
def user_data(u): return {'id':u.id,'name':u.name,'email':u.email,'created_at':u.created_at}
def incident_data(i):
 d={c.name:getattr(i,c.name) for c in Incident.__table__.columns}; d['analysis']={c.name:getattr(i.analyses[-1],c.name) for c in AIAnalysis.__table__.columns} if i.analyses else None; return d
def owned(db,u,id):
 i=db.query(Incident).filter_by(id=id,user_id=u.id).first()
 if not i: raise HTTPException(404,'Incident not found')
 return i
@app.post('/api/auth/register',status_code=201)
def register(data:Register,db:Session=Depends(get_db)):
 if db.query(User).filter_by(email=data.email).first(): raise HTTPException(409,'Email already registered')
 u=User(name=data.name,email=data.email,hashed_password=password_hash(data.password)); db.add(u); db.commit(); db.refresh(u); return user_data(u)
@app.post('/api/auth/login')
def login(data:Login,db:Session=Depends(get_db)):
 u=db.query(User).filter_by(email=data.email.strip().lower()).first()
 if not u or not verify(data.password,u.hashed_password): raise HTTPException(401,'Invalid email or password')
 return {'access_token':jwt.encode({'sub':str(u.id),'jti':secrets.token_urlsafe(24),'exp':datetime.now(timezone.utc)+timedelta(hours=12)},SECRET,algorithm='HS256'),'token_type':'bearer','user':user_data(u)}
@app.get('/api/auth/me')
def me(u:User=Depends(current)): return user_data(u)
@app.post('/api/auth/logout')
def logout(credentials:HTTPAuthorizationCredentials=Depends(security),u:User=Depends(current),db:Session=Depends(get_db)):
 payload=jwt.decode(credentials.credentials,SECRET,algorithms=['HS256']); db.add(RevokedToken(jti=payload['jti'],expires_at=datetime.fromtimestamp(payload['exp'],timezone.utc))); db.commit(); return {'message':'Signed out'}
@app.post('/api/incidents',status_code=201)
def create(data:IncidentCreate,db:Session=Depends(get_db),u:User=Depends(current)):
 try: prediction=predict(data.title,data.description)
 except (OSError,ValueError): raise HTTPException(503,'Prediction models unavailable. Train the models first.')
 i=Incident(user_id=u.id,**data.model_dump(),**prediction); db.add(i); db.flush(); db.add(AIAnalysis(incident_id=i.id,**analyze(i.title,i.description,prediction))); db.commit(); db.refresh(i); return incident_data(i)
@app.get('/api/incidents')
def incidents(search:str='',category:str='',priority:str='',status:str='',sort:Literal['asc','desc']='desc',page:int=Query(1,ge=1),page_size:int=Query(10,ge=1,le=100),db:Session=Depends(get_db),u:User=Depends(current)):
 q=db.query(Incident).filter_by(user_id=u.id)
 if search: q=q.filter(or_(Incident.title.ilike('%'+search+'%'),Incident.description.ilike('%'+search+'%')))
 if category: q=q.filter(Incident.predicted_category==category)
 if priority: q=q.filter(Incident.predicted_priority==priority)
 if status: q=q.filter(Incident.status==status)
 total=q.count(); q=q.order_by(Incident.created_at.asc() if sort=='asc' else Incident.created_at.desc(),Incident.id.desc()); return {'items':[incident_data(i) for i in q.offset((page-1)*page_size).limit(page_size).all()],'total':total,'page':page,'page_size':page_size}
@app.get('/api/incidents/{incident_id}')
def detail(incident_id:int,db:Session=Depends(get_db),u:User=Depends(current)): return incident_data(owned(db,u,incident_id))
@app.patch('/api/incidents/{incident_id}/status')
def status(incident_id:int,data:Status,db:Session=Depends(get_db),u:User=Depends(current)):
 i=owned(db,u,incident_id); i.status=data.status; db.commit(); db.refresh(i); return incident_data(i)
@app.post('/api/ai/analyze/{incident_id}')
def reanalyze(incident_id:int,db:Session=Depends(get_db),u:User=Depends(current)):
 i=owned(db,u,incident_id)
 try: IncidentCreate(title=i.title,description=i.description,affected_system=i.affected_system or '',environment=i.environment,reporter=i.reporter or '')
 except ValidationError: raise HTTPException(422,INSUFFICIENT)
 prediction={k:getattr(i,k) for k in ['predicted_category','category_confidence','predicted_priority','priority_confidence']}; db.add(AIAnalysis(incident_id=i.id,**analyze(i.title,i.description,prediction))); db.commit(); db.refresh(i); return incident_data(i)
@app.get('/api/dashboard/stats')
def stats(db:Session=Depends(get_db),u:User=Depends(current)):
 q=db.query(Incident).filter_by(user_id=u.id); return {'total':q.count(),'open':q.filter_by(status='Open').count(),'critical':q.filter_by(predicted_priority='P1').count(),'high':q.filter_by(predicted_priority='P2').count(),'resolved':q.filter_by(status='Resolved').count()}
@app.get('/api/dashboard/charts')
def charts(db:Session=Depends(get_db),u:User=Depends(current)):
 q=db.query(Incident).filter_by(user_id=u.id); rows=q.all(); counts=lambda key:[{'name':k,'value':sum(getattr(i,key)==k for i in rows)} for k in sorted(set(getattr(i,key) for i in rows))]; weeks={}
 for i in rows:
  week=(i.created_at.date()-timedelta(days=i.created_at.weekday())).isoformat(); weeks[week]=weeks.get(week,0)+1
 return {'category':counts('predicted_category'),'priority':counts('predicted_priority'),'weekly':[{'name':k,'value':v} for k,v in sorted(weeks.items())], 'prediction_distribution':counts('predicted_category')}
@app.get('/api/dashboard/recent-incidents')
def recent(db:Session=Depends(get_db),u:User=Depends(current)): return [incident_data(i) for i in db.query(Incident).filter_by(user_id=u.id).order_by(Incident.id.desc()).limit(5)]
def evaluation():
 try: return json.loads((Path(__file__).parent/'ml/artifacts/evaluation.json').read_text())
 except (OSError,ValueError): raise HTTPException(503,'Evaluation unavailable; train the models first')
@app.get('/api/evaluation/summary')
def summary(u:User=Depends(current)): return evaluation()
@app.get('/api/evaluation/models')
def models(u:User=Depends(current)): return evaluation()['tasks']
@app.get('/api/evaluation/confusion-matrices')
def matrices(u:User=Depends(current)): return {task:{v:{'labels':x['labels'],'matrix':x['confusion_matrix']} for v,x in data['versions'].items()} for task,data in evaluation()['tasks'].items()}
