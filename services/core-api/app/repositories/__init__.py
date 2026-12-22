"""Todo o SQL do core-api, separado por assunto.

Uma função daqui recebe a sessão aberta e devolve linhas ou tipos
simples. Não abre sessão (perderia o `app.user_id` do RLS), não conhece
HTTP e não decide nada: a decisão é de `services/`.
"""
