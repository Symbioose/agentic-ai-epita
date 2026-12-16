"""Tables et graphiques du rapport, recalculés à partir des CSV bruts.

    python -m evaluation.analyser            # lit resultats/
"""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from evaluation.solutions import copier_resolu
from medic import audit, config, espace, scenarios

ORDRE = ["simple", "planifie", "complet"]
NOMS = {"simple": "Simple", "planifie": "Planifié", "complet": "Complet"}
COULEURS = {"simple": "#257de0", "planifie": "#f47230", "complet": "#00b894"}
ROLES = {"executant": "#257de0", "planificateur": "#f47230", "relecteur": "#00b894"}
ENCRE, DISCRET, GRILLE = "#191919", "#666666", "#e6e6e6"
MISE_AU_POINT = ("S01", "S02", "S03", "S04")  # seuls tickets regardés pour régler l'agent
PUISSANCE_W = 20  # seulement sans puissance.csv : ordre de grandeur d'un MacBook M2 en charge
ISSUES = {  # ce que l'utilisateur constate à la fin
    "reussi": ("Réussi", "#00b894"), "echec_avoue": ("Échec reconnu", "#b8bcc4"),
    "abstention": ("Abstention à tort", "#7d838f"), "faux_corrige": ("Faux « corrigé »", "#d63031"),
}

plt.rcParams.update({
    "font.size": 9, "axes.edgecolor": GRILLE, "axes.labelcolor": DISCRET, "text.color": ENCRE,
    "xtick.color": DISCRET, "ytick.color": DISCRET, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRILLE, "grid.linewidth": 0.6, "axes.axisbelow": True,
    "axes.titlesize": 10, "axes.titleweight": "bold", "axes.titlelocation": "left", "figure.dpi": 160,
})


def intervalle(df: pd.DataFrame, calcul, tirages: int = 5000) -> tuple[float, float]:
    """IC 95 % par bootstrap sur les SCÉNARIOS, pas sur les exécutions.

    Les répétitions du même ticket se ressemblent : les traiter comme
    indépendantes donnerait un intervalle trop étroit.
    """
    alea = np.random.default_rng(0)
    groupes = [g for _, g in df.groupby("scenario_id")]
    valeurs = []
    for _ in range(tirages):
        tirage = pd.concat([groupes[i] for i in alea.integers(0, len(groupes), len(groupes))])
        valeurs.append(calcul(tirage))
    valeurs = [v for v in valeurs if np.isfinite(v)]
    return tuple(np.percentile(valeurs, [2.5, 97.5])) if valeurs else (np.nan, np.nan)


def issue(l) -> str:
    if l.succes:
        return "reussi"
    return {"corrige": "faux_corrige", "echec": "echec_avoue", "panne": "echec_avoue"}.get(l.statut, "abstention")


def ajouter_energie(df: pd.DataFrame, couts: pd.DataFrame, fichier: Path) -> pd.DataFrame:
    """Énergie du GPU par exécution, en intégrant la puissance relevée chaque seconde par nvidia-smi."""
    if not fichier.exists():
        return df.assign(wh=df.duree_s * PUISSANCE_W / 3600)
    p = pd.read_csv(fichier, header=None, names=["t", "w", "charge", "mem"], skipinitialspace=True)
    p["t"] = pd.to_datetime(p.t, format="%Y/%m/%d %H:%M:%S.%f", utc=True)
    c = couts.assign(fin=pd.to_datetime(couts.timestamp, utc=True))
    c["debut"] = c.fin - pd.to_timedelta(c.latency_ms, unit="ms")
    cles = ["scenario_id", "variante", "repetition"]
    bornes = c.groupby(cles).agg(debut=("debut", "min"), fin=("fin", "max")).reset_index()
    bornes["wh"] = [p.w[(p.t >= b.debut) & (p.t <= b.fin)].mean() * (b.fin - b.debut).total_seconds() / 3600
                    for b in bornes.itertuples()]
    return df.merge(bornes[[*cles, "wh"]], on=cles, how="left")


def tokens_par_succes(d: pd.DataFrame) -> float:
    return d.tokens.sum() / d.succes.sum() if d.succes.sum() else np.inf


def resumer(df: pd.DataFrame) -> pd.DataFrame:
    lignes = []
    for v in ORDRE:
        d = df[df.variante == v]
        if d.empty:
            continue
        bas, haut = intervalle(d, lambda x: x.succes.mean())
        ecart_rep = d.groupby("repetition").succes.mean().std()
        lignes.append({
            "variante": v, "executions": len(d), "succes_pct": 100 * d.succes.mean(),
            "ic_bas": 100 * bas, "ic_haut": 100 * haut, "ecart_type_repetitions": 100 * ecart_rep,
            "latence_s": d.duree_s.mean(), "latence_ecart_type": d.duree_s.std(),
            "tokens": d.tokens.mean(), "tokens_ecart_type": d.tokens.std(),
            "tokens_par_succes": tokens_par_succes(d),
            "wh_par_scenario": d.wh.mean(), "wh_par_succes": d.wh.sum() / max(d.succes.sum(), 1),
            "pannes_pct": 100 * d.panne.mean(), "appels": d.appels.mean(),
            "appels_echoues_pct": 100 * d.appels_echoues.sum() / d.appels.sum(),
            # « corrige » annoncé alors que les tests cachés disent non : le pire cas pour l'utilisateur
            "faux_corriges": int((d.issue == "faux_corrige").sum()),
            # Quand l'agent dit « corrigé », à quelle fréquence est-ce vrai ?
            "corriges_fiables_pct": 100 * d[d.statut == "corrige"].succes.mean(),
        })
    return pd.DataFrame(lignes)


def ecarts(df: pd.DataFrame) -> pd.DataFrame:
    """Comparaisons appariées : même ticket, même répétition, deux variantes."""
    df = df.assign(faux=(df.issue == "faux_corrige").astype(int))
    t = df.pivot_table(index=["scenario_id", "repetition"], columns="variante", values=["succes", "tokens", "faux"])
    lignes = []
    for a, b in (("simple", "planifie"), ("planifie", "complet"), ("simple", "complet")):
        if a not in t["succes"] or b not in t["succes"]:
            continue
        d = pd.DataFrame({"s": t["succes"][b] - t["succes"][a], "k": t["tokens"][b] / t["tokens"][a],
                          "f": t["faux"][b] - t["faux"][a]}).dropna().reset_index()
        bas, haut = intervalle(d, lambda x: x.s.mean())
        faux_bas, faux_haut = intervalle(d, lambda x: x.f.mean())
        lignes.append({"de": a, "vers": b, "gain_succes_pts": 100 * d.s.mean(), "ic_bas": 100 * bas,
                       "ic_haut": 100 * haut, "gagnes": int((d.s > 0).sum()), "perdus": int((d.s < 0).sum()),
                       "ratio_tokens_median": d.k.median(), "ecart_faux_corriges_pts": 100 * d.f.mean(),
                       "faux_ic_bas": 100 * faux_bas, "faux_ic_haut": 100 * faux_haut})
    return pd.DataFrame(lignes)


def verifier_temoins(dossier: Path) -> pd.DataFrame:
    """Un témoin est juste s'il réussit sur la solution de référence (il échoue déjà sur le bug)."""
    lignes = []
    for s in scenarios.charger():
        if s.statut_attendu != "corrige":
            continue
        resolu = copier_resolu(s)
        for fichier in sorted((dossier / "audit").glob(f"{s.id}_complet_*.jsonl")):
            temoins = [e["details"] for e in audit.lire(fichier) if e["evenement"] == "test témoin"]
            retenu = next((t for t in temoins if t["retenu"]), None)
            juste = bool(retenu) and espace.essayer_test(resolu, retenu["code"])[0]
            lignes.append({"scenario_id": s.id, "repetition": int(fichier.stem.rsplit("_", 1)[1]),
                           "essais": len(temoins), "retenu": bool(retenu), "juste": juste})
        espace.supprimer(resolu)
    return pd.DataFrame(lignes)


def figures(df: pd.DataFrame, couts: pd.DataFrame, resume: pd.DataFrame, dossier: Path) -> None:
    dossier.mkdir(exist_ok=True)

    def sauver(fig, nom):
        fig.savefig(dossier / f"{nom}.pdf", bbox_inches="tight", metadata={"CreationDate": None})
        fig.savefig(dossier / f"{nom}.png", bbox_inches="tight")
        plt.close(fig)

    presents = [v for v in ORDRE if v in set(df.variante)]
    noms = [NOMS[v] for v in presents]
    y = np.arange(len(presents))[::-1]

    # 1. Taux de succès et intervalle de confiance
    fig, ax = plt.subplots(figsize=(6, 1.9))
    for yi, (_, l) in zip(y, resume.iterrows()):
        ax.plot([l.ic_bas, l.ic_haut], [yi, yi], color=COULEURS[l.variante], lw=2, solid_capstyle="round")
        ax.plot(l.succes_pct, yi, "o", ms=9, color=COULEURS[l.variante], mec="white", mew=1.5)
        ax.annotate(f"{l.succes_pct:.0f} %", (l.succes_pct, yi), xytext=(0, 8), textcoords="offset points", ha="center")
    ax.set(yticks=y, yticklabels=noms, xlim=(0, 100), ylim=(-0.5, len(presents) - 0.3), xlabel="Scénarios réussis (%), IC 95 %")
    ax.grid(axis="y", visible=False)
    sauver(fig, "succes")

    # 1 bis. Comment se terminent les exécutions ?
    parts = df.groupby("variante").issue.value_counts(normalize=True).unstack(fill_value=0) * 100
    fig, ax = plt.subplots(figsize=(6, 2.1))
    gauche = np.zeros(len(presents))
    for cle, (nom, couleur) in ISSUES.items():
        val = np.array([parts.loc[v].get(cle, 0) for v in presents])
        ax.barh(y, val, left=gauche, height=0.5, color=couleur, edgecolor="white", linewidth=1.5, label=nom)
        for yi, g, x in zip(y, gauche, val):
            if x >= 4:
                ax.text(g + x / 2, yi, f"{x:.0f}", ha="center", va="center", fontsize=8,
                        color="white" if cle in ("faux_corrige", "abstention") else ENCRE)
        gauche += val
    ax.set(yticks=y, yticklabels=noms, xlabel="Part des exécutions (%)", xlim=(0, 100))
    ax.grid(axis="y", visible=False)
    ax.legend(frameon=False, ncol=4, loc="lower left", bbox_to_anchor=(-0.12, 1), fontsize=8, columnspacing=1, handlelength=1.2)
    sauver(fig, "issues")

    # 2. Tokens par exécution
    fig, ax = plt.subplots(figsize=(6, 2.3))
    boites = ax.boxplot([df[df.variante == v].tokens / 1000 for v in presents], positions=y, orientation="horizontal",
                        widths=0.45, patch_artist=True, showfliers=False, medianprops={"color": ENCRE, "lw": 1.5},
                        whiskerprops={"color": DISCRET}, capprops={"color": DISCRET}, boxprops={"lw": 0})
    alea = np.random.default_rng(0)
    for b, v, yi in zip(boites["boxes"], presents, y):
        b.set_facecolor(COULEURS[v]); b.set_alpha(0.35)
        x = df[df.variante == v].tokens / 1000
        ax.scatter(x, yi + alea.uniform(-0.13, 0.13, len(x)), s=14, color=COULEURS[v], edgecolors="white", linewidths=0.5, zorder=3)
    ax.set(yticks=y, yticklabels=noms, xlabel="Tokens par exécution (milliers)", xlim=(0, None))
    ax.grid(axis="y", visible=False)
    sauver(fig, "tokens_boxplot")

    # 3. Succès par scénario
    t = df.pivot_table(index="scenario_id", columns="variante", values="succes", aggfunc="sum")[presents]
    n = int(df.groupby(["scenario_id", "variante"]).size().max())
    fig, ax = plt.subplots(figsize=(5.2, 4))
    teintes = matplotlib.colors.LinearSegmentedColormap.from_list("b", ["#eef4fc", "#257de0"])
    ax.imshow(t.values, cmap=teintes, vmin=0, vmax=n, aspect="auto")
    for i in range(t.shape[0]):
        for j in range(t.shape[1]):
            ax.text(j, i, f"{int(t.values[i, j])}/{n}", ha="center", va="center", color="white" if t.values[i, j] > n * 0.6 else ENCRE)
    ax.set_xticks(range(len(presents)), noms); ax.xaxis.tick_top()
    ax.set_yticks(range(len(t)), [s.replace("_", " ") for s in t.index])
    ax.set_xticks(np.arange(-0.5, len(presents)), minor=True); ax.set_yticks(np.arange(-0.5, len(t)), minor=True)
    ax.grid(False); ax.grid(which="minor", color="white", lw=2); ax.tick_params(which="both", length=0)
    for cote in ax.spines.values():
        cote.set_visible(False)
    sauver(fig, "succes_par_scenario")

    # 4. Qui consomme les tokens ?
    par_role = couts.groupby(["variante", "role"]).total_tokens.sum().unstack(fill_value=0)
    nb = df.groupby("variante").size()
    fig, ax = plt.subplots(figsize=(6, 2.1))
    gauche = np.zeros(len(presents))
    for role, couleur in ROLES.items():
        if role not in par_role:
            continue
        val = np.array([par_role.loc[v, role] / nb[v] / 1000 for v in presents])
        ax.barh(y, val, left=gauche, height=0.45, color=couleur, edgecolor="white", linewidth=1.5, label=role.replace("executant", "exécutant").capitalize())
        for yi, g, x in zip(y, gauche, val):
            if x > 0.9:
                ax.text(g + x / 2, yi, f"{x:.1f}", ha="center", va="center", color="white" if role == "executant" else ENCRE, fontsize=8)
        gauche += val
    ax.set(yticks=y, yticklabels=noms, xlabel="Tokens moyens par exécution (milliers)")
    ax.grid(axis="y", visible=False)
    ax.legend(frameon=False, ncol=3, loc="lower left", bbox_to_anchor=(0, 1))
    sauver(fig, "tokens_par_role")

    # 5. Cumul des tokens, scénarios triés du plus cher au moins cher
    fig, ax = plt.subplots(figsize=(6, 2.6))
    for v in presents:
        c = df[df.variante == v].groupby("scenario_id").tokens.sum().sort_values(ascending=False).cumsum() / 1000
        ax.plot(range(1, len(c) + 1), c, color=COULEURS[v], lw=2, marker="o", ms=4, label=NOMS[v])
    ax.set(xlabel="Nombre de scénarios (du plus cher au moins cher)", ylabel="Tokens cumulés (milliers)", ylim=(0, None))
    ax.legend(frameon=False)
    sauver(fig, "tokens_cumules")

    # 6. Taille des appels
    fig, ax = plt.subplots(figsize=(6, 2.2))
    ax.hist(couts.total_tokens, bins=np.arange(0, couts.total_tokens.max() + 250, 250), color="#257de0", edgecolor="white")
    ax.set(xlabel="Tokens par appel (prompt + réponse)", ylabel="Nombre d'appels")
    sauver(fig, "histogramme_appels")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--dossier", type=Path, default=config.RACINE / "resultats")
    dossier = p.parse_args().dossier
    df = pd.read_csv(dossier / "executions.csv")
    couts = pd.read_csv(dossier / "costs.csv")
    df["duree_s"] = df.duree_s.fillna(0)
    df["issue"] = [issue(l) for l in df.itertuples()]
    df = ajouter_energie(df, couts, dossier / "puissance.csv")

    tables = dossier / "tables"
    tables.mkdir(exist_ok=True)
    jeu = df.scenario_id.str[:3].isin(MISE_AU_POINT)
    resume = resumer(df)
    sorties = {
        "resume": resume,
        "resume_mise_au_point": resumer(df[jeu]),
        "resume_jamais_vus": resumer(df[~jeu]),
        "ecarts": ecarts(df),
        "ecarts_jamais_vus": ecarts(df[~jeu]),
        "temoins": verifier_temoins(dossier),
        "scenarios_plus_chers": couts.groupby(["scenario_id", "variante"]).agg(
            appels=("call_id", "size"), prompt_tokens=("prompt_tokens", "sum"), completion_tokens=("completion_tokens", "sum"),
            total_tokens=("total_tokens", "sum")).reset_index().sort_values("total_tokens", ascending=False),
        "appels_par_role": couts.groupby(["variante", "role"]).agg(
            appels=("call_id", "size"), tokens=("total_tokens", "sum"), latence_ms=("latency_ms", "mean")).reset_index(),
        "statuts_appels": couts.groupby(["model", "status"]).size().rename("appels").reset_index(),
    }
    for nom, table in sorties.items():
        table.round(2).to_csv(tables / f"{nom}.csv", index=False)
        print(f"\n== {nom}\n{table.round(1).head(15).to_string(index=False)}")

    alteres = [l.scenario_id for l in df.itertuples() if isinstance(l.sceau, str) and not audit.verifier(
        dossier / "audit" / f"{l.scenario_id}_{l.variante}_{l.repetition}.jsonl", l.sceau)[0]]
    total_audit = sum(json.loads(x)["n"] > 0 for f in (dossier / "audit").glob("*.jsonl") for x in f.read_text().splitlines())
    print(f"\nJournaux d'audit : {len(df) - len(alteres)}/{len(df)} intacts, {total_audit} entrées")
    figures(df, couts, resume, dossier / "figures")


if __name__ == "__main__":
    main()
