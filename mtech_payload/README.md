# MTech Payload (Omalauncher OWL App)

Inspetor detalhado de payloads JSON das interfaces MTech para AgroCenter, construído como um app nativo em **OWL (level 28)** para o [Omalauncher](https://github.com/SimonSchubert/omarchy-widgets) com backend em Python.

## Recursos

- **Painel de Análise**: KPIs de registros executados/pendentes, alertas de consistência, rotas/interfaces, schemas, distribuição por data e top produtores/entidades.
- **Registros**: Busca textual, filtros por status (`Todos`, `Alertas`, `Exec`, `Pend`, `Com PDF`), rota e data, paginação e drill-down completo de cada registro.
- **PDFs Embutidos (PDF64)**: Validação, prévia de texto, extração de KPIs do demonstrativo e exportação individual ou em lote para `/sdcard/Documents/MTech`.
- **Importação de Arquivos**: Seletor do Android (`+ Android`) e navegador direto do sistema Arch (`+ Arch`).
- **Exportação e Compartilhamento**:
  - Pacote `.ZIP` de auditoria (CSVs por rota + relatório executivo em PDF/HTML/MD)
  - Artefato `.MD` pronto para Issues (geral ou de um registro específico)
  - Planilha `.CSV` (separada por `;`)
  - JSON limpo (sem Base64 e com campos expandidos)
  - **Pacote `.ZIP` do código fonte** do próprio app para compartilhamento

## Estrutura

```text
mtech_payload/
  cli.py                   # CLI backend (Omalauncher OWL + desktop)
  db.py                    # SQLite (MER/DER), normalização, idempotência SHA-1 e Dossiê 360°
  data_catalog.py          # Biblioteca de Dados (rota/campo) + exportação MD/PDF
  dossier_pdf.py           # PDF executivo do Dossiê do Lote com gráficos SVG
  der_export.py            # Gerador do diagrama DER em SVG e PDF A4 paisagem (1 página)
  report_zip.py            # Gerador de pacotes ZIP e relatório executivo
  README.md                # Este arquivo
```

## Dependências

No Arch Linux do Omalauncher, instale os pacotes declarados em `requires`:

```bash
pacman -S --needed python poppler python-weasyprint
```

## Instalação

1. Clone este repositório ou extraia o `.zip` do código fonte:
   ```bash
   git clone https://github.com/brunocorisco86/mtech-payload.git
   cd mtech-payload
   ```

2. Copie o app e a pasta do backend para o diretório de widgets do Omalauncher:
   ```bash
   mkdir -p ~/.config/omalauncher/widgets
   cp mtech-payload.owl ~/.config/omalauncher/widgets/
   cp -r mtech_payload ~/.config/omalauncher/widgets/
   ```

3. *(Opcional)* Se o seu usuário no Arch não for `root`, ajuste a variável `let cli` em `mtech-payload.owl` para apontar para o caminho correto de `cli.py`:
   ```owl
   let cli = "/home/<seu-usuario>/.config/omalauncher/widgets/mtech_payload/cli.py"
   ```

4. Valide o app com o `owl-check`:
   ```bash
   owl-check ~/.config/omalauncher/widgets/mtech-payload.owl
   ```

O app aparecerá automaticamente no app drawer do Omalauncher como **MTech Payload**.

## Licença

MIT
