from pathlib import Path
from functools import lru_cache
import joblib
@lru_cache
def model(task): return joblib.load(Path(__file__).parent/'artifacts'/f'{task}_best.joblib')
def predict(title,description):
 text=title+' '+description; result={}
 for task in ('category','priority'):
  m=model(task); probs=m.predict_proba([text])[0]; idx=probs.argmax(); result['predicted_'+task]=str(m.classes_[idx]); result[task+'_confidence']=float(probs[idx])
 return result
