"""Public generation-model choices, separate from snapshot/embedding settings."""
import json
import os
import re
from dataclasses import replace
from pathlib import Path


def question_models(settings):
    if settings.llm_provider == 'none':
        return dict(provider='none', default_model=None, models=[], source='configured')
    models = {}

    def add(model_id, label=None):
        if isinstance(model_id, str) and re.fullmatch(r'[\w./:@+-]{1,200}', model_id):
            models.setdefault(model_id, dict(id=model_id, label=label or model_id.removeprefix('codex:')))

    add(settings.llm_model)
    source = 'configured'
    if settings.llm_models:
        for model_id in settings.llm_models:
            add(model_id)
    elif settings.llm_provider == 'codex-cli':
        # The CLI transport ignores custom user config, so do not load models.json
        # (which may describe a different provider). Never read authentication files.
        path = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex'))) / 'models_cache.json'
        try:
            cached = json.loads(path.read_text())
            rows = cached.get('models', []) if isinstance(cached, dict) else []
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, dict) or row.get('visibility') != 'list' or not row.get('supported_in_api', False):
                    continue
                slug = row.get('slug')
                if isinstance(slug, str):
                    model_id = ('codex:' if settings.llm_model.startswith('codex:') else '') + slug
                    label = row.get('display_name')
                    add(model_id, label if isinstance(label, str) else None)
            if len(models) > 1:
                source = 'codex_cache'
        except (OSError, ValueError):
            pass  # Keep the configured default usable when the CLI cache is absent.
    return dict(provider=settings.llm_provider, default_model=settings.llm_model,
                models=list(models.values()), source=source)


def settings_for_model(settings, model_id):
    if model_id is None:
        return settings
    if model_id not in {item['id'] for item in question_models(settings)['models']}:
        raise ValueError('所选模型不在当前可选列表中，请刷新模型列表后重试')
    return replace(settings, llm_model=model_id)


def settings_for_job(settings, job):
    """Restore an accepted choice even if the default or model cache has changed."""
    model = job.get('model')
    if not model:
        return settings  # Legacy jobs remain guarded by their configuration hash.
    if model['provider'] != settings.llm_provider:
        raise ValueError('该任务的模型供应商已改变，请选择模型并创建新的分析任务')
    return replace(settings, llm_model=model['id'])
