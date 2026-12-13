/*
 * UniTrack - HTMX konfiguracio.
 *
 * Egyetlen celja van: a HTMX alapbeallitas szerint NEM cserel tartalmat
 * hibas (4xx) valasz eseten, ezert az urlaphibak - amiket a szerver HTML
 * toredekkent ad vissza 409/415/422 statusszal - lathatatlanok maradnanak.
 * Itt engedelyezzuk a cserelest a kliensoldali hibakra, hogy a felhasznalo
 * lassa, mi a baj.
 *
 * Az 5xx szandekosan kimarad: azt nem az urlap melle, hanem a rendszer-savba
 * tartozik jelezni, es a reszleteket nem mutatjuk a felhasznalonak.
 *
 * JavaScript nelkul is mukodik minden urlap: a szerver ilyenkor teljes oldalt
 * rendere a mezoszintu hibakkal (lasd `app/web/routes.py`).
 */
(function () {
  if (!window.htmx) {
    return;
  }
  window.htmx.config.responseHandling = [
    { code: "204", swap: false },
    { code: "[23]..", swap: true },
    { code: "4..", swap: true, error: false },
    { code: "5..", swap: false, error: true },
  ];
})();
