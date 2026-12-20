DistrictMap is a schematic of the facilities and the proposed routes. It supports the plan; it is never the only place a fact appears.

Props: `facilities` (`{id, name, type: 'warehouse' | 'chc' | 'phc', x, y}` in a 600 by 320 box), `recipient`, `sources`, `routes` (`{from, to, kind}`, `kind: 'alt'` draws a dashed line), `live` (ids with a live shortage), `onPick(id)`, `label`.

- Squares are warehouses, diamonds CHCs, circles PHCs. Solid line is the proposal, dashed another verified option.
- The live pulse stops under reduced motion; the destination keeps its red outline.
- The geography here is invented. Replace coordinates with the district's real projection when wiring real data.
