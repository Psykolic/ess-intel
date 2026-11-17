"""Estimativas financeiras ESS baseadas nas proporções informadas pelo usuário.

O Gamelog fornece bounties, NÃO confirma transações da wallet ou saldo do ESS.
Todos os resultados representam o período filtrado e são calculados em ISK
inteiros com arredondamento apenas ao final.
"""
from decimal import Decimal, ROUND_HALF_UP

PAYOUT_RATE = Decimal("0.60")
PAYOUT_TAX_RATE = Decimal("0.10")
ESS_RATE = Decimal("0.40")
ESS_WITHDRAWAL_RATE = Decimal("0.70")

# O que sobra para a carteira: 60% do payout bruto menos 10% de desconto = 54%.
PAYOUT_NET_RATE = PAYOUT_RATE * (1 - PAYOUT_TAX_RATE)


def _round_isk(value):
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def payout_net_of(gross):
    """Payout líquido (54%) de um valor bruto do Gamelog, em ISK inteiros."""
    return _round_isk(Decimal(str(gross)) * PAYOUT_NET_RATE)


def calculate_ess_economy(bounty_gross, withdrawal_rate=ESS_WITHDRAWAL_RATE):
    """Calcula divisão 60/40, desconto de 10% sobre 60% e saque de 70% do ESS."""
    rate = Decimal(str(withdrawal_rate))
    if not rate.is_finite() or not Decimal('0') <= rate <= Decimal('1'):
        raise ValueError('Percentual de saque deve estar entre 0% e 100%.')
    gross = Decimal(str(bounty_gross))
    if not gross.is_finite() or gross < 0:
        raise ValueError("O bounty bruto deve ser não negativo e finito.")
    payout = gross * PAYOUT_RATE
    tax = payout * PAYOUT_TAX_RATE
    ess = gross * ESS_RATE
    withdraw = ess * rate
    return {
        "bounty_gross": _round_isk(gross),
        "payout_gross": _round_isk(payout),
        "payout_tax": _round_isk(tax),
        "payout_net": _round_isk(payout - tax),
        "ess_accrued": _round_isk(ess),
        "ess_withdrawal": _round_isk(withdraw),
        "ess_not_withdrawn": _round_isk(ess - withdraw),
        "payout_ratio": float(PAYOUT_RATE),
        "tax_ratio": float(PAYOUT_TAX_RATE),
        "ess_ratio": float(ESS_RATE),
        "ess_withdrawal_ratio": float(rate),
    }
