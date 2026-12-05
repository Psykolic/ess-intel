# Mapa do intel em caixas — desenho (aprovado pelo dono em 05/12)

Substitui a proposta hexagonal (`2026-12-05-mapa-hexagonal-design.md`).

## Intenção

Decisão do dono (05/12): o mapa hexagonal foi reprovado. A proposta aprovada é a
**"B - estilo Dotlan"**: cada sistema é uma caixa com nome e saltos, perto da posição
real, norte para cima e stargates em linhas retas.

## Tarefas

A execução vai pela esteira do agent-hub, uma tarefa por PR, em ordem:

1. **Disposição sem Qt** (`eve_intel/map/boxlayout.py`): centro de cada caixa em
   unidades de cena, sem sobreposição, determinística e cacheada. **Esta tarefa.**
2. Desenho em caixas (`scene.py`, `items.py`): nome, saltos, seleção e stargates.
3. Clique no sistema mais próximo e enquadramento.
4. Rota destacada.

Fora de escopo desta tarefa: `scene.py`, `items.py`, `view.py`, `styles.py`.

## Desenho da disposição

Constantes: `BOX_W=92`, `BOX_H=48`; folga entre caixas `GAP_W=12`, `GAP_H=12`
(célula de `104` × `60`).

Algoritmo aprovado (referência):

```text
cell_w, cell_h = BOX_W + GAP_W, BOX_H + GAP_H
x = node.x ; y = -node.y        # o y do SDE cresce para o NORTE; na tela y cresce para baixo
k = max(cell_w, cell_h) * 0.85 / mediana(distância de cada nó ao vizinho espacial mais próximo)
    (1 se a mediana for zero)
p = {i: [(x_i - min x) * k, (y_i - min y) * k]}   # iterar nos ordenados por system_id

repetir até 1500 vezes, parando quando nada mover:
  para cada par (a, b), a < b:
    dx = b.x - a.x; dy = b.y - a.y; ox = cell_w - abs(dx); oy = cell_h - abs(dy)
    se ox > 0 e oy > 0:
      se ox / cell_w < oy / cell_h:
        s = (ox / 2 + 0.5) * (1 se dx >= 0 senão -1); a.x -= s; b.x += s
      senão:
        s = (oy / 2 + 0.5) * (1 se dy >= 0 senão -1); a.y -= s; b.y += s
```

Se ao fim ainda houver sobreposição, ampliar tudo e repetir. O resultado **nunca**
pode ter caixas sobrepostas, inclusive com nós de coordenadas idênticas e com um
único nó.

## Decisões

- O banco e `sde/parsers.py` não mudam: a inversão do norte é só do layout de
  exibição. O mesmo banco continua servindo o intel avulso.
- O resultado é determinístico e independe da ordem de `nodes`/`edges`; fica em
  cache de memória (`lru_cache`).
- `ui/map_layout_loader.py` passa a aquecer o cache de `box_layout` além do
  `hex_layout` atual. O desenho hexagonal só sai na tarefa 2; nada é removido agora.
- Sem Qt em `boxlayout.py`; `scripts/verify.sh` verde em Linux e Windows.

## Critérios de aceite

Testes em `tests/test_map_boxlayout.py`, com `fixtures/hex_region.json` como dados
reais:

- zero sobreposição de retângulos `BOX_W` × `BOX_H`;
- mesmo resultado com `nodes`/`edges` embaralhados;
- sistema com `node.y` maior fica mais alto (y de cena menor), em caso sintético
  sem colisão;
- 150 nós sintéticos em tempo razoável (limite folgado para o runner Windows);
- coordenadas idênticas e layout de um nó não quebram;
- nenhum import de Qt.
