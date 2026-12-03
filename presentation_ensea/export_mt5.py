"""Export des bougies de l'or depuis MetaTrader 5, pour le notebook de la séance ENSEA.

À lancer sous Windows, terminal MetaTrader 5 ouvert et connecté à un compte DÉMO :

    pip install MetaTrader5 pandas
    python export_mt5.py

Le script vérifie que le compte est un compte démo, trouve l'or chez le courtier
(XAUUSDm chez Exness, XAUUSD ailleurs), lit son spread et écrit xauusd_h1.csv
(5 000 bougies H1, avec la taille du point pour convertir le spread en prix).

La fonction envoyer_ordre reprend le code de la slide « Du signal à l'ordre ».
Elle n'est appelée que si ENVOYER_ORDRE vaut True, et refuse tout compte réel.
Rien ici n'est un conseil d'investissement : sur un CFD à effet de levier, on peut
perdre très vite la totalité de sa mise.
"""
import sys

import MetaTrader5 as mt5
import pandas as pd

MOTIF = "*XAUUSD*"          # nom de l'or chez le courtier
UNITE = mt5.TIMEFRAME_H1
NOMBRE = 5000
FICHIER = "xauusd_h1.csv"
ENVOYER_ORDRE = False       # passer à True pour tester un ordre au lot minimum, compte démo seulement


def connecter():
    if not mt5.initialize():
        sys.exit(f"Connexion à MetaTrader 5 impossible : {mt5.last_error()}")
    compte = mt5.account_info()
    if compte is None:
        sys.exit("Aucun compte connecté dans le terminal.")
    demo = compte.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO
    print(f"Compte {compte.login} chez {compte.company} : {'DÉMO' if demo else 'RÉEL'}")
    return demo


def trouver_symbole():
    symboles = mt5.symbols_get(MOTIF)
    if not symboles:
        sys.exit(f"Aucun symbole ne correspond à {MOTIF} chez ce courtier.")
    sym = symboles[0].name
    if not mt5.symbol_select(sym, True):
        sys.exit(f"Impossible d'afficher {sym} dans le Market Watch.")
    info = mt5.symbol_info(sym)
    print(f"Symbole : {sym} · spread actuel {info.spread} points · point {info.point} "
          f"· lot minimum {info.volume_min}")
    return sym, info


def exporter(sym, info):
    bars = mt5.copy_rates_from_pos(sym, UNITE, 0, NOMBRE)
    if bars is None or len(bars) == 0:
        sys.exit(f"Aucune bougie reçue : {mt5.last_error()}")
    df = pd.DataFrame(bars)
    df["time"] = pd.to_datetime(df["time"], unit="s")   # heure du serveur du courtier
    df["point"] = info.point
    df.to_csv(FICHIER, index=False)
    print(f"{len(df)} bougies de {df['time'].iloc[0]} à {df['time'].iloc[-1]} écrites dans {FICHIER}")


def mode_remplissage(info):
    """Le mode accepté dépend du courtier et du symbole (sinon : code 10030)."""
    if info.filling_mode & 2:
        return mt5.ORDER_FILLING_IOC
    if info.filling_mode & 1:
        return mt5.ORDER_FILLING_FOK
    return mt5.ORDER_FILLING_RETURN


def atr(sym, n=14):
    b = pd.DataFrame(mt5.copy_rates_from_pos(sym, UNITE, 0, n + 1))
    vrai = pd.concat([b["high"] - b["low"], (b["high"] - b["close"].shift()).abs(),
                      (b["low"] - b["close"].shift()).abs()], axis=1).max(axis=1)
    return vrai.iloc[1:].mean()


def envoyer_ordre(sym, info, signal):
    """signal : +1 achat, -1 vente, 0 rien. Lot minimum, stop à 2 ATR envoyé avec l'ordre."""
    if mt5.account_info().trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
        print("Compte réel : ordre refusé par le script.")
        return None
    if signal == 0:
        return None
    tick = mt5.symbol_info_tick(sym)
    prix = tick.ask if signal > 0 else tick.bid
    ordre = dict(
        action=mt5.TRADE_ACTION_DEAL, symbol=sym,
        volume=info.volume_min,
        type=mt5.ORDER_TYPE_BUY if signal > 0 else mt5.ORDER_TYPE_SELL,
        price=prix, sl=round(prix - signal * 2 * atr(sym), info.digits),
        type_filling=mode_remplissage(info),
        deviation=20, magic=2026, comment="demo ENSEA")
    r = mt5.order_send(ordre)
    if r is None:
        print("Ordre non transmis :", mt5.last_error())
    else:
        ok = r.retcode == mt5.TRADE_RETCODE_DONE
        print(f"Ordre {'exécuté' if ok else 'refusé'} : code {r.retcode}, {r.comment}")
    return r


if __name__ == "__main__":
    try:
        demo = connecter()
        sym, info = trouver_symbole()
        exporter(sym, info)
        if ENVOYER_ORDRE:
            if demo:
                envoyer_ordre(sym, info, signal=+1)
            else:
                print("ENVOYER_ORDRE ignoré : ce n'est pas un compte démo.")
    finally:
        mt5.shutdown()
