"""Configuração do core-api, lida do ambiente.

Variáveis sem default são obrigatórias: o serviço falha ao subir se
faltarem, em vez de rodar com MASTER_KEY vazia e só descobrir quando a
primeira credencial for cifrada (ARQUITETURA.md §11.1).
"""

from functools import lru_cache

from age_contracts.servico import AI_WORKER, CORE_API, chave_da_direcao
from pydantic import Field, RedisDsn, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    service_name: str = "core-api"
    environment: str = Field(default="development")

    # --- Banco ---
    database_url: str
    db_schema_own: str = "core"
    db_schema_read: str = "ai"
    db_pool_size: int = 10
    db_echo: bool = False

    # --- Redis: fila + stream de turno ---
    redis_url: RedisDsn

    # --- Segredos (§4.3) ---
    master_key: str = Field(min_length=32)
    # A que está saindo, durante uma troca (`.\age.ps1 rotate-key`).
    master_key_previous: str = ""
    jwt_signing_key: str = Field(min_length=32)
    service_jwt_secret: str = Field(min_length=32)

    # Uma chave por direção (age_contracts/servico.py). Vazia = derivada
    # de `service_jwt_secret`.
    service_key_core_to_worker: str = ""
    service_key_worker_to_core: str = ""

    # --- Tokens (§4.1.1) ---
    access_token_ttl_seconds: int = 15 * 60
    refresh_token_ttl_seconds: int = 30 * 24 * 60 * 60

    # --- Serviços vizinhos ---
    ai_worker_internal_url: str = "http://ai-worker:8001"
    public_base_url: str = "http://localhost:3000"

    # --- Stream de turno (§7.1) ---
    turn_stream_ttl_seconds: int = 3600

    # --- Rate limit (§2219, §9.1) ---
    # Configurável porque o número certo depende do ambiente: o smoke
    # test faz dezenas de logins seguidos de um IP só, e CI roda tudo
    # atrás de um NAT. Em vez de o teste contornar o limite, ele o
    # ajusta — o caminho exercitado continua sendo o de produção.
    #
    # Os defaults valem para produção. Login: 5 tentativas por e-mail em
    # 15 min é folgado para quem erra a senha e estreito para quem
    # chuta. O limite por IP é mais alto porque uma casa com NAT
    # compartilha IP, e seria injusto bloquear a família porque alguém
    # errou a senha três vezes.
    rate_limit_enabled: bool = True
    rate_limit_login_per_email: str = "5/900"
    rate_limit_login_per_ip: str = "20/900"
    # 20/hora, e não 5: um IP legítimo é compartilhado. Uma república,
    # um laboratório da faculdade ou um escritório atrás de NAT criam
    # várias contas no mesmo dia, e 5 bloqueia o uso real enquanto 20
    # ainda contém o laço automatizado (que faria milhares). A bateria
    # de smoke cria ~11 contas do mesmo IP, e foi ela que mostrou que o
    # número de partida estava errado.
    rate_limit_register_per_ip: str = "20/3600"
    rate_limit_refresh_per_ip: str = "60/300"
    # Mais baixo, e por usuário: cada chamada aqui gasta token de uma
    # chave de API de verdade (§2219).
    rate_limit_llm_per_user: str = "30/60"
    # Simultâneos, não por minuto. Três de quatro vagas do worker: uma
    # pessoa com várias abas trabalha, e sobra uma para as outras.
    max_concurrent_turns: int = 3
    max_concurrent_streams: int = 10
    rate_limit_upload_per_user: str = "30/300"
    # O Pomodoro lê o dia de tempos em tempos e manda um foco a cada
    # ciclo. Dois por segundo sobra até para reenviar o que juntou offline.
    rate_limit_pomodoro_per_token: str = "120/60"

    # Teto da instância para valores em dinheiro. `false` esconde o
    # custo de TODA conta, inclusive das que têm `show_cost_usd`
    # ligado — é a chave que o operador vira quando decide que custo em
    # dólar não é assunto do usuário final.
    #
    # Contagem de token continua visível: o que some é a tradução para
    # dinheiro, que é a parte que revela a margem de quem opera.
    cost_display_enabled: bool = True
    rate_limit_llm_verify_per_user: str = "10/300"
    rate_limit_push_test_per_user: str = "5/300"

    # --- Google Agenda (§3.2.5) ---
    # Do projeto criado no Google Cloud. Vazios, o botão de conectar some.
    rate_limit_google_per_user: str = "20/300"
    google_client_id: str = ""
    google_client_secret: str = ""
    # Para onde o Google devolve a pessoa. Vazio, sai de `public_base_url`.
    # Tem de ser igual ao cadastrado lá, letra por letra.
    google_redirect_uri: str = ""

    # Contato que o serviço de notificação recebe junto do aviso, para o caso
    # de abuso (RFC 8292). Genérico: não é dado de ninguém.
    push_contact: str = "mailto:operador@example.com"

    # --- Reset de senha ---
    # Por e-mail, apertado: cada pedido manda um e-mail de verdade para
    # a caixa de alguém, e sem teto a rota vira um jeito de inundar a
    # caixa de terceiros. Por IP, mais folgado pelo mesmo motivo do login
    # (NAT compartilhado).
    rate_limit_reset_request_per_email: str = "3/3600"
    rate_limit_reset_request_per_ip: str = "10/3600"
    # Quem tem o link tenta poucas vezes; adivinhar o token (256 bits) é
    # inviável, então o limite só existe para não virar laço gratuito.
    rate_limit_reset_confirm_per_ip: str = "20/900"
    # Curto: o link fica numa caixa de e-mail, que é lida em outros
    # dispositivos e às vezes encaminhada.
    password_reset_ttl_seconds: int = 30 * 60

    # --- E-mail (SMTP) ---
    # Vazio = nenhum envio. Em desenvolvimento o link vai para o log, para
    # testar sem servidor de e-mail; em produção NUNCA, porque o link é
    # uma credencial e o log é lido por mais gente.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "Age <nao-responda@age.localhost>"
    # STARTTLS ligado por padrão. Desligar só para o Mailpit local, que
    # não fala TLS.
    smtp_starttls: bool = True

    # --- Cota do modo de chave de instância (§3451) ---
    # Aplicada a contas NOVAS, em USD. A cota efetiva de cada conta vive
    # em `core.users.monthly_quota_usd` (migration 0010), e é ela que o
    # worker consulta — este valor é só o ponto de partida.
    #
    # A separação importa: mudar este número não afeta quem já tem conta,
    # e liberar uma conta específica (a do operador) é um UPDATE numa
    # linha, sem tocar em configuração de serviço. É também o que torna
    # cobrança, um dia, uma mudança de dado.
    #
    # 0 = ilimitado, igual a NULL na coluna.
    default_monthly_quota_usd: float = 2.0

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
    def google_callback(self) -> str:
        return (
            self.google_redirect_uri
            or f"{self.public_base_url.rstrip('/')}/oauth/callback/google"
        )

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
