# Claude Code Useful Skills

Coleção pessoal de skills úteis para o [Claude Code](https://claude.com/claude-code), distribuída como um **marketplace de plugins**. Cada skill é um plugin independente: instale só as que quiser.

## Instalação

Dentro do Claude Code, adicione o marketplace:

```
/plugin marketplace add anderson-souza/claude-code-useful-skills
```

Depois instale a skill desejada:

```
/plugin install session-audit@useful-skills
```

Ou navegue pelas skills disponíveis com `/plugin` e escolha pela interface.

Pelo terminal, o equivalente é:

```bash
claude plugin marketplace add anderson-souza/claude-code-useful-skills
claude plugin install session-audit@useful-skills
```

### Atualizar

```
/plugin marketplace update useful-skills
```

### Remover

```
/plugin uninstall session-audit@useful-skills
/plugin marketplace remove useful-skills
```

## Skills disponíveis

| Skill | Descrição |
| --- | --- |
| [`session-audit`](skills/session-audit/SKILL.md) | Audita uma sessão do Claude Code a partir do transcript e gera um relatório HTML interativo com linha do tempo, tokens, custo, subagentes e sugestões de melhoria. |

## Estrutura do repositório

```
.
├── .claude-plugin/
│   └── marketplace.json      # catálogo do marketplace (um plugin por skill)
└── skills/
    └── <nome-da-skill>/
        ├── SKILL.md          # obrigatório: frontmatter + instruções
        ├── scripts/          # opcional
        ├── references/       # opcional
        └── assets/           # opcional
```

Cada entrada em `marketplace.json` usa `"source": "./"` com `"strict": false` e aponta para a pasta da skill em `skills`. Assim as skills ficam numa estrutura plana, sem precisar de um `plugin.json` por skill.

## Adicionando uma nova skill

1. Crie `skills/<nome-da-skill>/SKILL.md` com frontmatter `name` e `description`.
2. Adicione uma entrada em `.claude-plugin/marketplace.json`:

   ```json
   {
     "name": "<nome-da-skill>",
     "description": "O que a skill faz.",
     "version": "1.0.0",
     "author": { "name": "Anderson Souza" },
     "source": "./",
     "strict": false,
     "skills": ["./skills/<nome-da-skill>"],
     "category": "productivity",
     "keywords": []
   }
   ```

3. Valide e teste localmente:

   ```bash
   claude plugin validate .
   claude plugin marketplace add ./
   claude plugin install <nome-da-skill>@useful-skills
   ```

4. Atualize a tabela de skills deste README.

Ao alterar uma skill existente, incremente o `version` dela no `marketplace.json` para que quem já instalou receba a atualização.
