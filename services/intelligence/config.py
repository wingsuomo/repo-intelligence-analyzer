import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read_env(path):
    values = {}
    if not Path(path).is_file():
        return values
    for raw in Path(path).read_text().splitlines():
        line = raw.strip().removeprefix('export ')
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        value = value.strip()
        values[key.strip()] = value[1:-1] if len(value)>1 and value[0]==value[-1] and value[0] in "\"'" else value.split(' #')[0]
    return values


@dataclass(frozen=True)
class Settings:
    llm_provider: str = 'none'
    llm_model: str = ''
    llm_base_url: str = ''
    llm_api_key: str = field(default='', repr=False)
    llm_models: tuple[str, ...] = ()
    codex_binary: str = 'codex'
    embedding_provider: str = 'none'
    embedding_model: str = ''
    embedding_base_url: str = ''
    embedding_api_key: str = field(default='', repr=False)
    timeout: int = 240
    max_chapters: int = 6
    max_tool_rounds: int = 3

    @classmethod
    def load(cls):
        env = {**read_env(os.environ.get('REPO_ENV_FILE', ROOT/'.env')), **os.environ}
        return cls(
            llm_provider=env.get('REPO_LLM_PROVIDER','none'), llm_model=env.get('REPO_LLM_MODEL',''),
            llm_base_url=env.get('REPO_LLM_BASE_URL','').rstrip('/'),
            llm_api_key=env.get('REPO_LLM_API_KEY',env.get('OPENAI_API_KEY','')),
            llm_models=tuple(m.strip() for m in env.get('REPO_LLM_MODELS','').split(',') if m.strip()),
            codex_binary=env.get('REPO_CODEX_BINARY','codex'),
            embedding_provider=env.get('REPO_EMBEDDING_PROVIDER','none'),
            embedding_model=env.get('REPO_EMBEDDING_MODEL',''),
            embedding_base_url=env.get('REPO_EMBEDDING_BASE_URL',env.get('REPO_LLM_BASE_URL','')).rstrip('/'),
            embedding_api_key=env.get('REPO_EMBEDDING_API_KEY',env.get('REPO_LLM_API_KEY',env.get('OPENAI_API_KEY',''))),
            timeout=max(15,min(600,int(env.get('REPO_MODEL_TIMEOUT','240')))),
            max_chapters=max(4,min(12,int(env.get('REPO_MAX_CHAPTERS','6')))),
            max_tool_rounds=max(1,min(6,int(env.get('REPO_MAX_TOOL_ROUNDS','3')))),
        )

    def public(self):
        return dict(llm_provider=self.llm_provider, llm_model=self.llm_model,
                    llm_enabled=self.llm_provider!='none', embedding_provider=self.embedding_provider,
                    embedding_model=self.embedding_model, embedding_enabled=self.embedding_provider!='none',
                    embedding_revision='614241f622f53c4eeff9890bdc4f31cfecc418b3' if self.embedding_provider=='fastembed' and self.embedding_model=='intfloat/multilingual-e5-small' else None,
                    max_chapters=self.max_chapters, max_tool_rounds=self.max_tool_rounds,
                    llm_key_configured=bool(self.llm_api_key), embedding_key_configured=bool(self.embedding_api_key))

    def identity(self):
        # Endpoint changes invalidate model outputs; credential rotation does not.
        spec={**self.public(),'llm_endpoint':self.llm_base_url,'embedding_endpoint':self.embedding_base_url,
              'workflow':'fusion-0.4.1','chunker':'dw-lines-0.1.0'}
        spec.pop('llm_key_configured'); spec.pop('embedding_key_configured')
        return hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:20]

    def validate(self):
        if self.llm_provider not in {'none','openai','codex-cli'}:
            raise ValueError('REPO_LLM_PROVIDER 必须为 none / openai / codex-cli')
        if self.embedding_provider not in {'none','openai','fastembed'}:
            raise ValueError('REPO_EMBEDDING_PROVIDER 必须为 none / openai / fastembed')
        if self.llm_provider!='none' and not self.llm_model:
            raise ValueError('请配置 REPO_LLM_MODEL')
        if self.embedding_provider!='none' and not self.embedding_model:
            raise ValueError('请配置 REPO_EMBEDDING_MODEL')
        for kind in ['llm','embedding']:
            if getattr(self,kind+'_provider')=='openai' and not getattr(self,kind+'_base_url').startswith(('https://','http://localhost','http://127.0.0.1')):
                raise ValueError(f'请配置 {kind} 的 HTTPS Base URL（本地服务可用 HTTP）')
