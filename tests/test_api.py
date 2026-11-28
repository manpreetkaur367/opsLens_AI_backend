import os
import tempfile
TEST_DIR = tempfile.TemporaryDirectory(prefix='opslens-tests-')
os.environ['DATABASE_URL']='sqlite:///' + TEST_DIR.name + '/test.db'
os.environ['JWT_SECRET']='test-secret-only'
os.environ.pop('GEMINI_API_KEY',None)
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.llm import gemini_service
gemini_service.ENV_FILE = Path(TEST_DIR.name) / "missing.env"
client=TestClient(app)

@pytest.mark.parametrize('origin', ['https://opslensai.vercel.app', 'https://ops-lens-ai-frontend.vercel.app'])
def test_production_frontend_cors(origin):
 for method in ('POST', 'GET'):
  response=client.options('/api/auth/login', headers={'Origin':origin,'Access-Control-Request-Method':method,'Access-Control-Request-Headers':'authorization,content-type'})
  assert response.status_code==200
  assert response.headers['access-control-allow-origin']==origin
  assert 'authorization' in response.headers['access-control-allow-headers'].lower()
  assert 'content-type' in response.headers['access-control-allow-headers'].lower()
  assert method in response.headers['access-control-allow-methods']
 response=client.get('/api/auth/me',headers={'Origin':origin})
 assert response.status_code==401
 assert response.headers['access-control-allow-origin']==origin

def test_unapproved_origin_cors():
 response=client.options('/api/auth/login',headers={'Origin':'https://untrusted.example','Access-Control-Request-Method':'POST'})
 assert response.status_code==400
 assert 'access-control-allow-origin' not in response.headers
@pytest.fixture(scope='module')
def auth():
 r=client.post('/api/auth/register',json={'name':'Test User','email':'test@example.com','password':'strongpassword'}); assert r.status_code==201
 r=client.post('/api/auth/login',json={'email':'test@example.com','password':'strongpassword'}); assert r.status_code==200
 return {'Authorization':'Bearer '+r.json()['access_token']}
@pytest.mark.parametrize('description,expected',[
 ('Server is unreachable and DNS requests are failing.','Network'),
 ('Application database connection repeatedly times out.','Database'),
 ('Users cannot log in because authentication tokens are expired.','Auth'),
 ('Submit button does not respond when users complete a form.','UI'),
])
def test_incident_scenarios(auth,description,expected):
 r=client.post('/api/incidents',headers=auth,json={'title':'Incident report','description':description,'environment':'Production'}); assert r.status_code==201, r.text
 d=r.json(); assert d['predicted_category'] in ['Network','Database','Auth','UI']; assert d['predicted_priority'] in ['P1','P2','P3','P4']; assert 0<=d['category_confidence']<=1 and 0<=d['priority_confidence']<=1
 if expected: assert d['predicted_category']==expected
 assert d['analysis']['analysis_status']=='unavailable'; assert 'verification' in d['analysis']['disclaimer']
@pytest.mark.parametrize('description',['','   ','x'*5001])
def test_invalid_descriptions(auth,description):
 assert client.post('/api/incidents',headers=auth,json={'title':'Test','description':description}).status_code==422
def test_invalid_payload_and_unauthorized(auth):
 assert client.get('/api/incidents').status_code==401
 assert client.post('/api/incidents',headers=auth,json={'title':'Test','description':'valid','environment':'Mars'}).status_code==422

def test_history_status_and_isolation(auth):
 result=client.get('/api/incidents?search=DNS&category=Network',headers=auth).json(); assert result['total']>=1
 id=result['items'][0]['id']; assert client.patch(f'/api/incidents/{id}/status',headers=auth,json={'status':'Resolved'}).json()['status']=='Resolved'
 assert client.get('/api/dashboard/stats',headers=auth).json()['resolved']>=1
 client.post('/api/auth/register',json={'name':'Other','email':'other@example.com','password':'strongpassword'})
 token=client.post('/api/auth/login',json={'email':'other@example.com','password':'strongpassword'}).json()['access_token']
 assert client.get(f'/api/incidents/{id}',headers={'Authorization':'Bearer '+token}).status_code==404

def test_gemini_failure_fallback(monkeypatch):
 monkeypatch.setenv('GEMINI_API_KEY','dummy')
 from google import genai
 def fail(*args,**kwargs): raise TimeoutError('timeout')
 monkeypatch.setattr(genai,'Client',fail)
 assert gemini_service.analyze('title','description',{})['analysis_status']=='unavailable'

def test_gemini_malformed_json(monkeypatch):
 monkeypatch.setenv('GEMINI_API_KEY','dummy')
 from google import genai
 class Fake:
  def __init__(self,**kwargs): self.models=self
  def generate_content(self,**kwargs): return type('Response',(),{'text':'not json'})()
 monkeypatch.setattr(genai,'Client',Fake)
 assert gemini_service.analyze('title','description',{})['analysis_status']=='unavailable'

def test_logout_revokes_token():
 token=client.post('/api/auth/login',json={'email':'test@example.com','password':'strongpassword'}).json()['access_token']
 headers={'Authorization':'Bearer '+token}
 assert client.post('/api/auth/logout',headers=headers).status_code==200
 assert client.get('/api/auth/me',headers=headers).status_code==401

def test_gemini_missing_key_message(monkeypatch, tmp_path):
 monkeypatch.delenv('GEMINI_API_KEY', raising=False)
 monkeypatch.setattr(gemini_service, 'ENV_FILE', tmp_path/'missing.env')
 data=gemini_service.analyze('title','description',{})
 assert data['analysis_status']=='unavailable' and 'not configured' in data['incident_summary']

@pytest.mark.parametrize('failures, expected_attempts, expected_status', [(2, 3, 'completed'), (3, 3, 'unavailable')])
def test_gemini_503_retries_are_bounded(monkeypatch, failures, expected_attempts, expected_status):
 monkeypatch.setenv('GEMINI_API_KEY', 'test-key')
 monkeypatch.setattr(gemini_service.time, 'sleep', lambda _: None)
 from google import genai
 import json
 class Unavailable(Exception): code=503
 class Fake:
  attempts=0
  def __init__(self, **kwargs): self.models=self
  def generate_content(self, **kwargs):
   Fake.attempts += 1
   if Fake.attempts <= failures: raise Unavailable()
   body={'incident_summary':'Summary','possible_root_cause':'Possible cause','impact_analysis':'Possible impact','troubleshooting_steps':['Check logs'],'recommended_team':'Operations','disclaimer':'Verify'}
   return type('Response', (), {'text':json.dumps(body)})()
 monkeypatch.setattr(genai, 'Client', Fake)
 assert gemini_service.analyze('title','description',{})['analysis_status'] == expected_status
 assert Fake.attempts == expected_attempts

def test_gemini_rate_limit_and_valid_response(monkeypatch):
 monkeypatch.setenv('GEMINI_API_KEY','test-key')
 from google import genai
 import json
 class RateLimit(Exception): code=429
 class Fake:
  def __init__(self,**kwargs): self.models=self
  def generate_content(self,**kwargs): raise RateLimit('secret detail')
 monkeypatch.setattr(genai,'Client',Fake)
 assert '429' in gemini_service.analyze('title','description',{})['incident_summary']
 class Success(Fake):
  def generate_content(self,**kwargs):
   body={'incident_summary':'Summary','possible_root_cause':'Possible cause','impact_analysis':'Possible impact','troubleshooting_steps':['Check logs'], 'recommended_team':'Operations','disclaimer':'Verify'}
   return type('Response',(),{'text':json.dumps(body)})()
 monkeypatch.setattr(genai,'Client',Success)
 assert gemini_service.analyze('title','description',{})['analysis_status']=='completed'

def test_reanalyze_preserves_predictions(auth, monkeypatch):
 monkeypatch.delenv('GEMINI_API_KEY', raising=False)
 before=client.get('/api/incidents/1',headers=auth).json()
 response=client.post('/api/ai/analyze/1',headers=auth)
 assert response.status_code==200
 after=response.json()
 for field in ['title','description','predicted_category','category_confidence','predicted_priority','priority_confidence']:
  assert after[field]==before[field]
 assert after['analysis']['analysis_status']=='unavailable'

def test_protected_pages_and_expired_session(auth):
 from datetime import datetime, timedelta, timezone
 from jose import jwt
 from app.main import SECRET
 for path in ['/api/auth/me','/api/dashboard/stats','/api/dashboard/charts','/api/dashboard/recent-incidents','/api/evaluation/summary','/api/evaluation/models','/api/evaluation/confusion-matrices','/api/incidents']:
  assert client.get(path,headers=auth).status_code==200, path
  assert client.get(path).status_code==401, path
 expired=jwt.encode({'sub':'1','jti':'expired-test','exp':datetime.now(timezone.utc)-timedelta(seconds=5)},SECRET,algorithm='HS256')
 assert client.get('/api/dashboard/stats',headers={'Authorization':'Bearer '+expired}).status_code==401

@pytest.mark.parametrize('payload,field', [
 ({'title':'mm','description':'jkknnnnnnnnm','affected_system':'m'}, 'title'),
 ({'title':'aaaaaa','description':'DNS lookup fails'}, 'title'),
 ({'title':'DNS failure','description':'asdfgh qwerty'}, 'description'),
 ({'title':'Application issue','description':'Application is not working properly.'}, 'description'),
 ({'title':'DNS failure','description':'   '}, 'description'),
 ({'title':'DNS failure','description':'DNS lookup fails','affected_system':'m'}, 'affected_system'),
 ({'title':'DNS failure','description':'DNS lookup fails','environment':'Mars'}, 'environment'),
])
def test_insufficient_incident_never_runs_ai(auth, monkeypatch, payload, field):
 import app.main as main
 def forbidden(*args, **kwargs): raise AssertionError('Invalid incidents must not reach AI')
 monkeypatch.setattr(main,'predict',forbidden)
 monkeypatch.setattr(main,'analyze',forbidden)
 result=client.post('/api/incidents',headers=auth,json=payload)
 assert result.status_code==422
 assert any(error['loc'][-1]==field for error in result.json()['detail'])

@pytest.mark.parametrize('title,description,system', [
 ('DNS down','DNS down',''),
 ('HTTP 503','API returns 503','API'),
 ('VPN issue','VPN is down','S3'),
 ('Database timeout','Database connections time out when the service starts.','Payments API'),
])
def test_valid_technical_incidents_get_predictions(auth,title,description,system):
 result=client.post('/api/incidents',headers=auth,json={'title':title,'description':description,'affected_system':system})
 assert result.status_code==201, result.text
 body=result.json()
 assert body['predicted_category'] in ['Network','Database','Auth','UI']
 assert body['predicted_priority'] in ['P1','P2','P3','P4']
 assert body['analysis']['analysis_status']=='unavailable'

def test_incomplete_existing_incident_cannot_be_reanalyzed(auth,monkeypatch):
 import app.main as main
 from app.database import SessionLocal
 from app.models import Incident
 def forbidden(*args, **kwargs): raise AssertionError('Incomplete incidents must not reach Gemini')
 with SessionLocal() as db:
  item=Incident(user_id=1,title='mm',description='jkknnnnnnnnm',affected_system='m',environment='Testing',reporter='',predicted_category='UI',predicted_priority='P4',category_confidence=.3,priority_confidence=.3)
  db.add(item);db.commit();incident_id=item.id
 monkeypatch.setattr(main,'analyze',forbidden)
 response=client.post(f'/api/ai/analyze/{incident_id}',headers=auth)
 assert response.status_code==422
 assert response.json()['detail']==main.INSUFFICIENT
