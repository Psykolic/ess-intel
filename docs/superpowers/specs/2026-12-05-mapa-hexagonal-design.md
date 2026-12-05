# Mapa do intel em hexágonos — desenho (aprovado pelo dono em 05/12)

> **Substituído em 05/12/2026** pela proposta "B - estilo Dotlan"
> (`2026-12-05-mapa-caixas-design.md`). O dono reprovou o mapa hexagonal; este
> documento fica apenas como histórico.

## Intenção
Queixa do dono: o layout atual dificulta selecionar sistemas com o mouse, e os nomes
são pouco legíveis. Referência visual: grade hexagonal com sistemas como estrelas.

## Objetivo e limites
- Clicar em qualquer ponto do hexágono seleciona o sistema; nome legível no zoom padrão.
  Os dois são o critério de aceite, **com dados reais**.
- Não é objetivo copiar a imagem de referência. Não muda parser, alertas, distâncias nem o ciclo.

## Abordagens
| Opção | Troca | Resultado |
|---|---|---|
| A. Casas vizinhas (face acesa = stargate) | área de clique máxima; precisa de disposição calculada | **escolhida pelo dono (05/12)** |
| B. Caminhos pelas bordas da grade | não cruza nomes; rotas longas e sinuosas | descartada |
| C. Linhas retas como a referência | simples; área de clique menor | descartada |

## Desenho
- Um sistema por hexágono. Stargate entre vizinhos: face em comum acesa. Vizinhos sem face
  acesa **não** têm stargate. Stargate entre não vizinhos: linha tracejada.
- Dentro do hexágono: estrela (cor pela segurança, como hoje), nome e jumps até o home.
- Mantidos: home, pulso de avistamento, seleção, hover, menu de contexto, zoom/pan,
  modos proximidade e região.
- Disposição calculada a partir do SDE, **determinística** (o mapa não muda de um dia
  para o outro), sem travar a interface, guardada em cache. Código sem Qt em `intel/eve_intel/map/`.
- Medido num protótipo (região de Tenal, home P-UCRP): proximidade 14 sistemas,
  13/13 stargates entre vizinhos; região 68 sistemas, 78/81.

## Escolhas do cockpit (o dono pode corrigir)
- Entra só no ESS-Intel (`ess-intel/intel/`); o avulso fica como está até o corte da F5.
- Mapa escuro, como o atual.
- Céu estrelado gerado pelo próprio programa (a foto da referência é de terceiros).
