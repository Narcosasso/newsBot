import { api } from "./api";

/** Condivide (o copia) il link di invito. */
export async function shareInvite(): Promise<string> {
  const inv = await api.createInvite();
  const url = `${location.origin}${inv.path}`;
  const text = "Ti invito su PokeVault: vediamo le nostre collezioni di carte Pokémon e facciamo scambi.";
  try {
    if (navigator.share) {
      await navigator.share({ title: "PokeVault", text, url });
      return "Invito pronto: valido 7 giorni, per una persona.";
    }
  } catch {
    /* condivisione annullata: copio */
  }
  await navigator.clipboard.writeText(url).catch(() => {});
  return `Link copiato: ${url}`;
}
