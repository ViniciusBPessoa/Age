"""Configuração do ai-worker."""

from functools import lru_cache

from age_contracts.servico import AI_WORKER, CORE_API, chave_da_direcao
from pydantic import Field, RedisDsn, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    service_name: str = "ai-worker"
    environment: str = Field(default="development")

    database_url: str
    db_schema_own: str = "ai"
    db_schema_read: str = "core"
    db_pool_size: int = 5
    db_echo: bool = False

    redis_url: RedisDsn

    # O worker LE a agenda pelo core-api, que e o dono dela (secao 3.4).
    core_api_internal_url: str = "http://core-api:8000"

    master_key: str = Field(min_length=32)
    # A que está saindo, durante uma troca (`.\age.ps1 rotate-key`).
    master_key_previous: str = ""
    service_jwt_secret: str = Field(min_length=32)

    # Uma chave por direção (age_contracts/servico.py). Vazia = derivada
    # de `service_jwt_secret`.
    service_key_core_to_worker: str = ""
    service_key_worker_to_core: str = ""

    # Quantos jobs em paralelo. Jobs de LLM são I/O-bound, então um valor
    # baixo já aproveita bem; o limite real é a cota do provedor.
    worker_concurrency: int = 4

    # Guarda contra turno pendurado (§7.1). O worker não vê o navegador,
    # então sem isto um job travado consome cota para sempre.
    turn_timeout_seconds: int = 300
    turn_stream_ttl_seconds: int = 3600

    # Orçamento do laço do orquestrador (§5.1).
    max_tool_iterations: int = 8

    # Tetos de UM turno (domain/orcamento.py). Folgados de propósito: um
    # turno normal gasta de 15 a 60 mil tokens, e um com PDF de 50
    # páginas e várias consultas passa de 200 mil. Existem para o turno
    # que saiu do controle, não para o pedido grande.
    turn_max_tokens: int = Field(default=400_000, ge=1)
    turn_max_cost_usd: float = Field(default=0.50, gt=0)
    turn_max_tool_calls: int = Field(default=40, ge=1)

    # --- Chave de instância (§3451) ---
    # A saída que a própria especificação previu para o atrito da chave
    # de API: "um modo opcional em que o operador fornece a chave com
    # cota por usuário — o esquema já suporta, mas aí o custo passa a
    # ser seu".
    #
    # Vive em variável de ambiente, e NÃO como uma linha de
    # `core.llm_credentials` com um `user_id` inventado. Duas razões: a
    # tabela é protegida por RLS com política `user_id = app.user_id`,
    # então uma credencial que não é de ninguém não tem como ser lida
    # sem furar a política — e furar o RLS é exatamente o que o projeto
    # inteiro evita (§4.2.2). A segunda é operacional: rotacionar a
    # chave do operador passa a ser trocar uma variável e reiniciar, sem
    # UPDATE em dado de usuário.
    #
    # Vazia = o comportamento anterior, cada usuário com a sua chave.
    instance_llm_api_key: str = ""
    instance_llm_provider: str = "deepseek"
    instance_llm_model: str = ""
    instance_llm_base_url: str = ""

    @property
    def turn_soft_deadline_seconds(self) -> float:
        """Depois disto o laço não começa outra volta."""
        return self.turn_timeout_seconds * 0.8

    @property
    def turn_hard_deadline_seconds(self) -> float:
        """Corta a chamada em andamento.

        Antes do `job_timeout` do ARQ: aquele cancela a tarefa inteira,
        e o turno ficava em `running` para sempre, com a tela esperando
        um fim que não vinha.
        """
        return self.turn_timeout_seconds * 0.95

    @field_validator("master_key_previous")
    @classmethod
    def _chave_anterior_inteira(cls, valor: str) -> str:
        if valor and len(valor) < 32:
            raise ValueError("MASTER_KEY_PREVIOUS precisa de 32 caracteres ou mais")
        return valor

    @field_validator("service_key_core_to_worker", "service_key_worker_to_core")
    @classmethod
    def _chave_de_servico_forte(cls, valor: str) -> str:
        if valor and len(valor) < 32:
            raise ValueError("chave de serviço precisa de 32 caracteres ou mais")
        return valor

    @property
    def chave_core_para_worker(self) -> str:
        return chave_da_direcao(
            self.service_key_core_to_worker,
            self.service_jwt_secret,
            emissor=CORE_API,
            destino=AI_WORKER,
        )

    @property
    def chave_worker_para_core(self) -> str:
        return chave_da_direcao(
            self.service_key_worker_to_core,
            self.service_jwt_secret,
            emissor=AI_WORKER,
            destino=CORE_API,
        )

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def has_instance_key(self) -> bool:
        return bool(self.instance_llm_api_key.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
