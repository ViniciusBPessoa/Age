"""O que o ai-worker chama (`/internal/*`), fora de /api/v1 e do ingress.

Separado das rotas públicas porque a autenticação é outra: aqui quem
fala é um serviço, com um token que diz em nome de quem (§7.3).
"""
