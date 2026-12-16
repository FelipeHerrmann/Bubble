# Bubble

App de anotações com grafo de bolinhas (no estilo do Obsidian, mais simples). Cada nota é uma bolinha: conecte arrastando o **+**, mude cor e tamanho, escreva em Markdown com `[[links]]`. Login com e-mail e senha; as notas ficam salvas no perfil de cada usuário.

## App de desktop (Linux)

```bash
./instalar.sh
```

Coloca o **Bubble** no menu de aplicativos e na Área de trabalho. Abre maximizado numa janela própria, sem login; as notas ficam em `~/.local/share/bolhas/bolhas.db`.

## Rodar localmente como site

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Abra http://127.0.0.1:5000. Localmente o banco é um SQLite (`bolhas.db`).

## Banco de dados (Supabase)

1. Crie um projeto em supabase.com (anote a senha do banco).
2. Em **Connect**, copie a connection string do **Session pooler** (porta 5432, host `...pooler.supabase.com`). A conexão direta usa IPv6 e não funciona no Render.
3. Troque `[YOUR-PASSWORD]` pela senha do banco.

As tabelas `users` e `notes` são criadas sozinhas na primeira vez que o app sobe.

## Deploy no Render

1. No Render: **New → Blueprint**, escolha este repositório.
2. Quando pedir `DATABASE_URL`, cole a connection string do Supabase.
3. `SECRET_KEY` é gerada pelo Render.

## Estrutura

- `app.py`: Flask, login (senhas com hash), API `/api/notes`
- `static/index.html`: o app (grafo + editor)
