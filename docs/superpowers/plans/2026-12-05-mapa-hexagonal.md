# Mapa em hexágonos — plano

**Spec:** `docs/superpowers/specs/2026-12-05-mapa-hexagonal-design.md` (aprovada pelo dono em 05/12).
Execução pela esteira do agent-hub, uma tarefa por PR, **em ordem** (a seguinte só entra
na fila depois do merge da anterior).

## Restrições de todas as tarefas
- Só `intel/` (e `app/` se um teste exigir). Não mexer no ciclo, parser, alertas nem em `ess/`.
- `eve_intel/map/hexgrid.py` e `styles.py` importáveis sem PySide6; sem dependência nova.
- Teste que falha na `main`; `CHANGELOG.md` de `intel/` em `[Não lançado]`; `./scripts/verify.sh`.
- Hexágono "pointy-top", coordenadas axiais `(q, r)`; centro
  `(√3·R·(q + r/2), 1.5·R·r)`; vizinhos `(1,0) (1,-1) (0,-1) (-1,0) (-1,1) (0,1)`.

## Tarefa 1 — disposição na grade (`intel/eve_intel/map/hexgrid.py`, sem Qt)
Interface:
- `hex_distance(a: tuple[int, int], b: tuple[int, int]) -> int`
- `hex_center(cell: tuple[int, int], radius: float) -> tuple[float, float]`
- `hex_layout(layout: MapLayout) -> dict[int, tuple[int, int]]` (system_id → célula)

Regras: uma célula por sistema, sem sobreposição; home em `(0, 0)`; **determinística**
(mesma entrada, mesmo resultado, em qualquer execução e em qualquer ordem de `nodes`/`edges`;
número fixo de iterações, semente fixa, nunca limite por relógio); cache em memória;
sistemas ligados preferem células vizinhas; a orientação do SDE (`x`, `y`) é preservada
quando possível. Um caminho que funciona: colocação inicial em largura a partir do home
nas células vizinhas livres, depois recozimento simulado curto.

Aceite, com a região real abaixo (`fixtures/hex_region.json`; criar o arquivo com este conteúdo):
- ao menos 75 das 81 ligações entre células vizinhas (referência: colocação em largura + 50 mil iterações de recozimento dão 78 em ~0,3 s);
- recorte com os sistemas a até 5 jumps do home: todas as ligações do recorte vizinhas,
  ou no máximo 1 não vizinha;
- calcula a região inteira em menos de 3 s no teste (meta na máquina do dono: ~1 s);
- grafo vazio de ligações, um único sistema e sistema sem rota não quebram.

Formato: `nodes[i] = [x, y, jumps]`, `links = [[i, j], ...]`, `home` = índice.

```json
{"home":40,"nodes":[[605,26,9],[789,500,15],[789,53,11],[211,132,8],[0,868,10],[395,868,1],[368,263,9],[447,553,5],[211,0,12],[526,263,6],[526,553,4],[684,500,15],[447,711,2],[921,526,13],[868,763,15],[974,737,15],[500,658,3],[737,289,12],[263,605,3],[421,26,10],[526,421,5],[1000,632,15],[132,0,13],[316,184,9],[789,579,16],[158,368,5],[500,26,9],[605,395,6],[395,105,8],[79,526,6],[132,711,7],[684,105,11],[605,263,7],[605,579,5],[132,816,8],[184,579,5],[553,79,8],[789,132,12],[737,368,13],[1000,816,14],[368,789,0],[263,79,9],[53,711,8],[395,184,8],[895,158,12],[289,0,11],[1000,158,13],[342,53,10],[526,184,7],[868,658,15],[184,763,8],[447,368,6],[316,658,2],[447,474,6],[684,26,10],[184,658,6],[368,711,1],[79,868,9],[105,605,6],[158,79,9],[605,474,6],[921,605,14],[737,447,14],[1000,553,15],[158,211,7],[158,289,6],[184,500,4],[79,237,7]],"links":[[0,36],[0,54],[1,24],[2,37],[2,44],[3,59],[3,64],[8,45],[9,20],[9,32],[10,7],[10,16],[10,33],[12,56],[13,61],[14,15],[14,39],[15,39],[16,12],[17,38],[18,52],[19,26],[20,10],[20,27],[20,51],[20,53],[20,60],[21,14],[21,15],[21,39],[22,8],[23,28],[25,66],[26,0],[26,36],[30,34],[30,42],[30,50],[31,17],[31,37],[34,50],[34,57],[35,29],[35,55],[35,58],[36,48],[38,62],[40,5],[41,3],[43,6],[43,23],[43,28],[44,13],[44,37],[44,46],[45,47],[47,19],[47,41],[48,9],[48,28],[48,43],[49,14],[53,51],[54,2],[54,31],[55,30],[56,40],[56,52],[57,4],[58,29],[61,21],[61,49],[61,63],[62,1],[62,11],[63,21],[64,65],[65,25],[65,67],[66,18],[66,35]]}
```

## Tarefa 2 — desenho e clique (`items.py`, `scene.py`)
- `MapScene.rebuild` usa `hex_layout` + `hex_center` com `R = styles.HEX_RADIUS = 50`.
- `SystemNodeItem` vira o hexágono inteiro: `shape()` = hexágono, então clique, hover e menu do
  botão direito funcionam **em qualquer ponto dele**. Dentro: estrela (cor pela segurança),
  nome (15 unidades de cena, branco com contorno escuro; home dourado) e jumps até o home.
- Stargate entre vizinhos: face comum acesa. Entre não vizinhos: linha tracejada.
  Vizinhos sem stargate: nenhuma marca.
- Mantidos: sinais, tooltip, seleção, pulso (inclusive movimento reduzido e pulsos repetidos),
  `node_item`, `node_count`, `edge_count`, `set_mode`.
- Remover rótulos externos (`SystemLabelItem`, `labels.py`, `test_map_labels.py`) e atualizar
  `intel/AGENTS.md` onde cita `map/labels.py`.
- Aceite: teste clica perto da borda (a 0,85·R do centro) e o sistema ativa; teste conta faces
  acesas e tracejadas num grafo conhecido.

## Tarefa 3 — enquadramento legível e céu (`view.py`, `scene.py`)
- `fit_to_bounds` nunca reduz abaixo de `styles.MIN_FIT_ZOOM = 0.75` (nome ≥ 11 px na tela);
  quando o mapa não couber, centraliza no home e o usuário arrasta/usa a roda (zoom manual
  continua podendo afastar até `MIN_ZOOM`).
- Fundo: céu estrelado gerado em código (semente fixa, sem imagem externa) e grade hexagonal
  fraca alinhada às células, no lugar da grade quadrada. Mapa continua escuro nos dois temas.
- Aceite: teste com a região real numa vista de 800×500 termina com `zoom >= 0.75` e o home
  visível; capturas (`grab`) anexadas ao relato.
