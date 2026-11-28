from proof.artwork import Artwork
from proof.regions import ordered_cells


def composite_surface(artwork: Artwork):
    colors = dict.fromkeys(artwork.region.cells)
    for layer in artwork.layers:
        for cell, color in layer:
            if color is not None:
                colors[cell] = color
    return tuple((cell, colors[cell]) for cell in ordered_cells(colors))
