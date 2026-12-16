"""Compare deux modèles sur la même architecture : petit (resultats/) et grand (resultats/grand_modele/).

    python -m evaluation.comparer
"""

import matplotlib.pyplot as plt
import pandas as pd

from evaluation.analyser import COULEURS, ENCRE, NOMS, ORDRE, intervalle, issue
from medic import config

DOSSIERS = {"4B": config.RACINE / "resultats", "27B": config.RACINE / "resultats" / "grand_modele"}


def main() -> None:
    lignes = []
    for modele, dossier in DOSSIERS.items():
        df = pd.read_csv(dossier / "executions.csv")
        df["faux"] = [issue(l) == "faux_corrige" for l in df.itertuples()]
        for v in ORDRE:
            d = df[df.variante == v]
            ligne = {"modele": modele, "variante": v, "executions": len(d), "tokens": d.tokens.mean(), "latence_s": d.duree_s.mean()}
            for nom, col in (("succes", "succes"), ("faux", "faux")):
                bas, haut = intervalle(d, lambda x: x[col].mean())
                ligne |= {nom: 100 * d[col].mean(), f"{nom}_bas": 100 * bas, f"{nom}_haut": 100 * haut}
            lignes.append(ligne)
    t = pd.DataFrame(lignes)
    t.round(2).to_csv(DOSSIERS["4B"] / "tables" / "modeles.csv", index=False)
    print(t.round(1).to_string(index=False))

    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.1), sharey=True)
    y = {(m, v): 4.2 * (m == "4B") + 2 - i for m in DOSSIERS for i, v in enumerate(ORDRE)}
    for ax, nom, titre in zip(axes, ("succes", "faux"), ("Succès (%)", "Faux « corrigé » (%)")):
        for l in t.itertuples():
            yi = y[l.modele, l.variante]
            ax.plot([getattr(l, f"{nom}_bas"), getattr(l, f"{nom}_haut")], [yi, yi], color=COULEURS[l.variante], lw=2, solid_capstyle="round")
            ax.plot(getattr(l, nom), yi, "o", ms=7, color=COULEURS[l.variante], mec="white", mew=1.2)
            ax.annotate(f"{getattr(l, nom):.0f}", (103, yi), va="center", fontsize=8, color=ENCRE, annotation_clip=False)
        ax.set(xlim=(0, 100), ylim=(-0.6, 6.8), title=titre)
        ax.grid(axis="y", visible=False)
    axes[0].set_yticks(list(y.values()), [f"{NOMS[v]}, {m}" for m, v in y])
    axes[1].tick_params(left=False)
    fig.subplots_adjust(wspace=0.16)
    figures = DOSSIERS["4B"] / "figures"
    fig.savefig(figures / "modeles.pdf", bbox_inches="tight", metadata={"CreationDate": None})
    fig.savefig(figures / "modeles.png", bbox_inches="tight")


if __name__ == "__main__":
    main()
