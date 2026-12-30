# Bubble

Notas que viram bolhas conectadas. Cada nota é uma bolha, você liga uma na outra e enxerga o conjunto num grafo. Tem também quadro kanban, sincronização entre computadores e conexão com o Claude.

**[Baixar o Bubble](https://felipeherrmann.github.io/Bubble/)** · Windows 10 e 11, Linux Mint, Ubuntu e derivados (64 bits)

![O Bubble aberto, com a lista de notas, o grafo e uma nota](docs/telas/claro.webp)

## Instalar

Os arquivos de cada versão ficam em [Releases](https://github.com/FelipeHerrmann/Bubble/releases/latest).

- **Linux:** baixe o `Bubble.AppImage`, permita executar como programa (botão direito → Propriedades → Permissões) e dê dois cliques.
- **Windows:** abra o `Bubble-Setup-Windows.exe`. O instalador ainda não tem assinatura digital. Se o Windows mostrar um aviso, clique em **Mais informações → Executar assim mesmo**.

Desde a versão 1.1, o próprio app avisa quando sai uma versão nova e faz a atualização.

## O que dá para fazer

- **Vários grafos:** um para cada projeto. A seta na aba do grafo troca, cria, renomeia e exclui.
- **Ligações com sentido:** relaciona, contribui, contradiz, difere, leva a, parte de, exemplo de, questiona. Escrever `[[título]]` no texto também liga.
- **Quadro kanban:** listas e cartões com etiquetas, prazo, descrição e nota ligada.
- **Seleção em massa:** Shift/Ctrl + clique, arrastar uma área ou Ctrl+A para mudar várias notas de uma vez.
- **Propriedades e histórico:** campos próprios e versões anteriores de cada nota.
- **Anexos:** imagens, PDFs e outros arquivos dentro da nota.
- **Personalização:** temas prontos ou criados por você, fontes, cor dos ícones e relógio.
- **Correção ortográfica** automática em português.
- **Conta opcional** para usar as mesmas notas em outros computadores. Sem conta, tudo fica só no seu.

## Usar com o Claude

Funciona no Linux, com o app do Claude ou o Claude Code.

1. No Bubble, abra **Configurações → Claude** e marque os grafos que ele pode ver.
2. Para ele também escrever, marque **Deixar o Claude criar, mudar e ligar notas nesses grafos**. Vem desligado.
3. Clique em **Conectar ao Claude**. Se o Claude estava aberto, feche e abra de novo.

Depois é só pedir, por exemplo: “olha o projeto no Bubble e cria uma nota com o que falta decidir”.

| Ação | O que faz |
| --- | --- |
| `listar_grafos`, `buscar_notas`, `ler_nota`, `notas_vizinhas` | Consultam os grafos liberados |
| `criar_nota` | Cria uma nota, já ligada a outra se quiser |
| `editar_nota` | Muda o título, acrescenta texto, troca um trecho ou reescreve |
| `ligar_notas` | Liga duas notas ou muda o tipo da ligação |

O Claude não apaga notas. Quando ele muda um texto, o anterior fica no histórico da nota. Com o Bubble aberto, as mudanças aparecem em poucos segundos. As notas que ele consulta são enviadas à Anthropic.

## Rodar pelo código (Linux)

```bash
git clone https://github.com/FelipeHerrmann/Bubble.git
cd Bubble
./instalar.sh
```

O `instalar.sh` coloca o Bubble no menu de aplicativos e na Área de trabalho, e avisa se faltar algum pacote do sistema.

| Arquivo | Para que serve |
| --- | --- |
| `desktop.py` | Abre a janela e o servidor local |
| `app.py` | Servidor: notas, quadros, anexos e configurações |
| `static/index.html` | A tela inteira do app |
| `conector.py` | Conexão com o Claude (MCP) |
| `sync.py` | Sincronização com a nuvem |
| `atualizar.py` | Atualização do app |
| `docs/` | O site |
| `packaging/` | Montagem dos instaladores |

As notas ficam em `~/.local/share/bolhas` no Linux (o nome antigo do app, mantido para ninguém perder notas) e em `%APPDATA%\Bubble` no Windows.

## Lançar uma versão

1. Mude o número em `versao.py`.
2. Crie e envie a tag com o mesmo número, por exemplo `git tag v1.2.0 && git push origin v1.2.0`.

O GitHub Actions monta os instaladores e publica o Release. O site e o app passam a oferecer a versão nova.
