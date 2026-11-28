"""Generate explicitly synthetic training examples with label-linked symptoms."""
import csv
from pathlib import Path
from itertools import product

SYMPTOMS = {
 'Network': [('Server unreachable', 'server is unreachable and DNS requests are failing'), ('DNS failure', 'DNS resolution failure prevents connections'), ('Gateway timeout', 'API gateway connection failure causes network connectivity timeout'), ('Packet loss', 'network packet loss interrupts connections'), ('VPN disconnected', 'VPN tunnel drops and remote network is unreachable')],
 'Database': [('Database timeout', 'application database connection repeatedly times out'), ('SQL failure', 'SQL query failure causes database errors'), ('Database unavailable', 'database server unavailable and connections fail'), ('Transaction rollback', 'database transaction rollback prevents writes'), ('Slow query', 'database query locks and times out')],
 'Auth': [('Login failure', 'users cannot log in because authentication tokens are expired'), ('Access denied', 'authentication access denied for valid accounts'), ('Session expired', 'authentication session expiration logs users out'), ('Token failure', 'expired authentication token prevents sign in'), ('Credentials rejected', 'login credentials rejected by identity provider')],
 'UI': [('Form button broken', 'submit button does not respond when users complete a form'), ('Broken navigation', 'page navigation link does not respond'), ('Rendering issue', 'UI page rendering displays broken layout'), ('Form submission failure', 'user interface form submission fails'), ('Display defect', 'dashboard screen displays incorrect labels')],
}
SEVERITY = {'P1':'Production is completely down for all users, critical outage with no workaround.', 'P2':'Production is severely degraded for many users and needs urgent attention.', 'P3':'Some users are affected but a workaround exists; normal investigation is needed.', 'P4':'Minor cosmetic or intermittent issue with minimal impact, low urgency.'}
def generate(path):
 path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
 with path.open('w',newline='') as f:
  w=csv.writer(f); w.writerow(['incident_id','title','description','category','priority','affected_system','environment'])
  for i,(cat, symptom, priority, system, env) in enumerate(product(SYMPTOMS, range(5), SEVERITY, ['portal','payments','inventory','reporting','identity'], ['Production','Testing']),1):
   title, description=SYMPTOMS[cat][symptom]
   w.writerow([i, f'{title} in {system}', f'{description}. {SEVERITY[priority]} Affected service: {system}; environment: {env}.', cat, priority, system, env])
if __name__=='__main__': generate(Path(__file__).resolve().parents[2]/'datasets/incidents.csv')
