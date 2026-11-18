"""EVETimer: services.report — relatórios Markdown."""

from evetimer.core.metrics import _fmt_isk, _fmt_duration


def cycle_report(stats_list, window_label="janela"):
    """Devolve o relatório em Markdown (string), sem escrever arquivo.

    Args:
        stats_list: lista de dicionários com estatísticas de personagens.
        window_label: rótulo da janela (padrão: "janela").

    Returns:
        string no formato Markdown.
    """
    # Filtra entradas válidas (sem error)
    valid = [
        s for s in stats_list
        if not s.get('error')
    ]

    total_cycles = sum(s.get('cycle_count', 0) for s in valid)
    total_isk = sum(int(s.get('total_isk', 0) or 0) for s in valid)
    total_duration = sum(s.get('duration_s', 0) for s in valid)

    # Melhor ciclo: maior biggest_bounty[0], ignorando None
    biggest_values = []
    for s in valid:
        bg = s.get('biggest_bounty')
        if bg is not None and isinstance(bg, (tuple, list)) and bg[0] is not None:
            biggest_values.append(bg[0])

    # Se há pelo menos um valor de bounty, inclui a linha "Melhor ciclo"
    has_bounty = len(biggest_values) > 0

    lines = []

    # Cabeçalho
    lines.append(f"# Relatório ESS — {window_label}")
    lines.append("")

    # Linhas de resumo
    lines.append(f"- Ciclos: {total_cycles}")
    lines.append(f"- ISK líquido: {_fmt_isk(total_isk)} ISK")
    lines.append(f"- Tempo ativo: {_fmt_duration(total_duration)}")

    if has_bounty:
        max_bounty = max(biggest_values)
        lines.append(f"- Melhor ciclo: {_fmt_isk(max_bounty)} ISK")

    lines.append(f"- Personagens: {len(valid)}")
    lines.append("")

    # Tabela apenas se houver dados (pelo menos uma entrada sem error)
    if not valid:
        lines.append("Sem dados no período.")
        return "\n".join(lines)

    lines.append("| Personagem | ISK/h | Ciclos |")
    lines.append("| --- | --- | --- |")

    # Ordena por isk_per_hour decrescente
    sorted_valid = sorted(valid, key=lambda s: s.get('isk_per_hour', 0), reverse=True)

    for s in sorted_valid:
        name = s.get('name', '')
        isk_per_hour = s.get('isk_per_hour', 0)
        cycles = s.get('cycle_count', 0)
        lines.append(f"| {name} | {_fmt_isk(isk_per_hour)} ISK/h | {cycles} |")

    lines.append("")

    return "\n".join(lines)
