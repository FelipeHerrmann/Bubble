# Bolhas

App de anotações com grafo de bolinhas (no estilo do Obsidian, mais simples). Cada nota é uma bolinha: conecte arrastando o **+**, mude cor e tamanho, escreva em Markdown com `[[links]]`. Login com e-mail e senha; as notas ficam salvas no perfil de cada usuário.

## Rodar localmente

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Abra http://127.0.0.1:5000. Localmente o banco é um SQLite (`bolhas.db`).

## Deploy no Render

O `render.yaml` cria um Web Service Python (gunicorn) e um Postgres. No Render: **New → Blueprint**, escolha este repositório e confirme.

Variáveis: `SECRET_KEY` (gerada pelo Render) e `DATABASE_URL` (do Postgres). Para usar outro Postgres (Neon, Supabase), troque `DATABASE_URL`.

## Estrutura

- `app.py`: Flask, login (senhas com hash), API `/api/notes`
- `static/index.html`: o app (grafo + editor)
