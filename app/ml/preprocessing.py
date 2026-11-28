import re

def clean_text(text):
 return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9_./:+#-]+', ' ', str(text).lower())).strip()


def clean_documents(documents):
 return [clean_text(document) for document in documents]
