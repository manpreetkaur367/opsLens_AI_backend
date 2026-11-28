"""Train and evaluate three distinct text classifiers for each task."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile
import joblib
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, precision_recall_fscore_support, confusion_matrix, classification_report, ConfusionMatrixDisplay
from sklearn.model_selection import GridSearchCV, cross_val_score, train_test_split
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer
from .preprocessing import clean_documents

ROOT = Path(__file__).resolve().parents[2]
ART = Path(__file__).parent / 'artifacts'
LABELS = {'category': {'Network', 'Database', 'Auth', 'UI'}, 'priority': {'P1', 'P2', 'P3', 'P4'}}

def train(dataset=None):
    dataset = Path(dataset) if dataset else ROOT / 'datasets' / 'incidents.csv'
    df = pd.read_csv(dataset)
    required = {'title', 'description', 'category', 'priority'}
    if not required.issubset(df.columns):
        raise ValueError(f'Dataset missing columns: {sorted(required - set(df.columns))}')
    initial, missing = len(df), df.isna().sum().to_dict()
    df = df.drop_duplicates(subset=['title', 'description', 'category', 'priority']).copy()
    df[['title', 'description']] = df[['title', 'description']].fillna('')
    for task, expected in LABELS.items():
        if set(df[task].dropna()) != expected or df[task].isna().any():
            raise ValueError(f'{task} labels must be exactly {sorted(expected)} with no missing labels')
    text = df.title.astype(str) + ' ' + df.description.astype(str)
    note = ('Bundled examples are synthetic and template-based; results do not establish real-world performance.' if dataset.resolve() == (ROOT / 'datasets' / 'incidents.csv').resolve() else 'External dataset: verify provenance and permitted use independently.')
    results = {'dataset': {'rows_original': initial, 'rows_after_deduplication': len(df), 'missing': missing, 'note': note}, 'tasks': {}}
    with tempfile.TemporaryDirectory(prefix='opslens-training-') as tmp:
        stage = Path(tmp)
        for task in ('category', 'priority'):
            Xtr, Xte, ytr, yte = train_test_split(text, df[task], test_size=.2, random_state=42, stratify=df[task])
            base = Pipeline([('tfidf', TfidfVectorizer()), ('model', LogisticRegression(max_iter=1000))])
            refined = Pipeline([('clean', FunctionTransformer(clean_documents, validate=False)), ('tfidf', TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=2)), ('model', LogisticRegression(max_iter=1000, class_weight='balanced', C=2))])
            alternative = Pipeline([('clean', FunctionTransformer(clean_documents, validate=False)), ('tfidf', TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=2)), ('model', MultinomialNB())])
            grid = GridSearchCV(alternative, {'model__alpha': [0.1, 0.5, 1.0]}, cv=3, scoring='f1_weighted', n_jobs=1)
            scores = {}
            for version, candidate in [('v1', base), ('v2', refined)]:
                scores[version] = float(cross_val_score(candidate, Xtr, ytr, cv=3, scoring='f1_weighted').mean())
                candidate.fit(Xtr, ytr)
            grid.fit(Xtr, ytr)
            scores['v3'] = float(grid.best_score_)
            versions = {'v1': base, 'v2': refined, 'v3': grid.best_estimator_}
            selected = max(versions, key=lambda version: scores[version])
            labels = sorted(LABELS[task])
            measurements = {}
            for version, model in versions.items():
                pred = model.predict(Xte)
                p, r, f, _ = precision_recall_fscore_support(yte, pred, average='weighted', zero_division=0)
                matrix = confusion_matrix(yte, pred, labels=labels)
                measurements[version] = {'accuracy': accuracy_score(yte, pred), 'precision': p, 'recall': r, 'f1': f, 'labels': labels, 'confusion_matrix': matrix.tolist(), 'classification_report': classification_report(yte, pred, output_dict=True, zero_division=0), 'algorithm': type(model.named_steps['model']).__name__}
                joblib.dump(model, stage / f'{task}_{version}.joblib')
            joblib.dump(versions[selected], stage / f'{task}_best.joblib')
            fig, ax = plt.subplots()
            ConfusionMatrixDisplay(confusion_matrix=np.array(measurements[selected]['confusion_matrix']), display_labels=labels).plot(ax=ax, colorbar=False)
            fig.tight_layout()
            fig.savefig(stage / f'{task}_confusion.png')
            plt.close(fig)
            results['tasks'][task] = {'versions': measurements, 'selected': selected, 'selection_explanation': ('Training-only 3-fold weighted F1: ' + ', '.join(f'{v.upper()} {scores[v]:.4f}' for v in versions) + f". V3 Naive Bayes alpha: {grid.best_params_['model__alpha']}. " + 'Highest score selects deployment; ties favor the earlier version. Test data was not used for selection.')}
        (stage / 'evaluation.json').write_text(json.dumps(results, indent=2))
        (stage / 'training-output.json').write_text(json.dumps(results['tasks'], indent=2))
        for task in LABELS:
            for version in ('v1', 'v2', 'v3', 'best'):
                joblib.load(stage / f'{task}_{version}.joblib').predict(['Example incident'])
        ART.mkdir(exist_ok=True)
        (ROOT / 'reports').mkdir(exist_ok=True)
        for path in stage.iterdir():
            destination = ROOT / 'reports' / path.name if path.suffix == '.png' or path.name == 'training-output.json' else ART / path.name
            shutil.copy2(path, destination)
    print(json.dumps(results['tasks'], indent=2))

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dataset', help='CSV containing title, description, category and priority')
    train(parser.parse_args().dataset)
