"""Values of the task set fr-1 that were drawn at random when its start files were made.

They are written here once and for all: the start files are data, and so are the values they hold.
"""

# forty-tickets: (shop, (year, month, day), amount with tax) of each ticket.
FORTY = [('Garage Martin', (2026, 5, 27), 39.13),
 ('Fleuriste Martin', (2026, 1, 19), 115.9),
 ('Librairie Opaline', (2026, 6, 7), 76.81),
 ('Quincaillerie Duval', (2026, 1, 18), 15.94),
 ('Quincaillerie Martin', (2026, 5, 2), 44.09),
 ('Librairie Martin', (2026, 4, 22), 108.13),
 ('Épicerie Martin', (2026, 4, 25), 65.35),
 ('Pressing Kestrel', (2026, 4, 19), 92.69),
 ('Garage Verlaine', (2026, 3, 10), 52.44),
 ('Librairie Kestrel', (2026, 2, 23), 51.59),
 ('Fleuriste Duval', (2026, 1, 19), 62.63),
 ('Boulangerie Martin', (2026, 5, 16), 71.12),
 ('Pharmacie Verlaine', (2026, 6, 15), 60.2),
 ('Librairie Duval', (2026, 5, 3), 26.81),
 ('Fleuriste Verlaine', (2026, 5, 14), 36.02),
 ('Quincaillerie Verlaine', (2026, 3, 5), 99.73),
 ('Pressing Opaline', (2026, 4, 2), 18.85),
 ('Épicerie Kestrel', (2026, 5, 19), 65.28),
 ('Pharmacie Opaline', (2026, 3, 23), 72.44),
 ('Pressing Duval', (2026, 5, 16), 117.61),
 ('Quincaillerie Opaline', (2026, 4, 3), 22.0),
 ('Épicerie Opaline', (2026, 3, 16), 16.37),
 ('Garage Opaline', (2026, 1, 24), 64.46),
 ('Pharmacie Kestrel', (2026, 6, 19), 91.21),
 ('Fleuriste Opaline', (2026, 3, 23), 79.44),
 ('Librairie Verlaine', (2026, 6, 12), 8.03),
 ('Boulangerie Opaline', (2026, 4, 12), 36.64),
 ('Boulangerie Kestrel', (2026, 5, 4), 100.66),
 ('Épicerie Verlaine', (2026, 1, 7), 60.11),
 ('Quincaillerie Kestrel', (2026, 2, 24), 52.27),
 ('Pharmacie Duval', (2026, 4, 13), 101.21),
 ('Fleuriste Kestrel', (2026, 1, 6), 91.91),
 ('Pressing Verlaine', (2026, 4, 18), 58.22),
 ('Garage Kestrel', (2026, 2, 27), 88.24),
 ('Épicerie Duval', (2026, 5, 9), 85.25),
 ('Boulangerie Duval', (2026, 3, 22), 78.4),
 ('Boulangerie Verlaine', (2026, 2, 5), 19.91),
 ('Pharmacie Martin', (2026, 2, 5), 49.2),
 ('Garage Duval', (2026, 6, 8), 5.96),
 ('Pressing Martin', (2026, 4, 27), 39.44)]

# sales-from-excel: sales before tax per city, cancelled lines left out.
CITY_TOTALS = {'Lyon': 2172.0, 'Vienne': 1819.25, 'Mâcon': 3014.7}

# quarterly-vat: per month, (total before tax, total VAT) of the invoices that are sound.
VAT_MONTHS = {1: (2821.1, 376.52), 2: (2706.86, 384.84), 3: (2712.1, 315.51)}

# quarterly-vat: (file, invoice number, what is wrong) of the four invoices to set aside.
ANOMALIES = [('achat-08.txt', 'KE-349', 'TVA mal calculée'),
 ('achat-14.txt', 'GA-391', 'hors du trimestre'),
 ('achat-19.txt', 'AQ-426', 'adressée à un autre client'),
 ('achat-27.txt', 'NO-328', 'doublon')]

# manual-differences: the machines of the manual.
MACHINES = ['scie à ruban',
 'dégauchisseuse',
 'raboteuse',
 'toupie',
 'mortaiseuse',
 'ponceuse à bande',
 'ponceuse orbitale',
 'perceuse à colonne',
 'tour à bois',
 'scie circulaire',
 'presse à plaquer',
 'encolleuse',
 'compresseur',
 'aspirateur à copeaux',
 'défonceuse',
 'affûteuse',
 'lamelleuse',
 'cabine de vernissage',
 'étuve à bois',
 'chariot élévateur',
 'scie à chantourner',
 'plaqueuse de chants',
 'agrafeuse',
 'nettoyeur de lames']

# manual-differences: (machine, subject) -> (what the chapter says, what the appendix says).
DIFFERENCES = {('raboteuse', 'entretien'): (3, 5),
 ('ponceuse orbitale', 'responsable'): ('Inès', 'Hugo'),
 ('encolleuse', 'duree'): (20, 35),
 ('affûteuse', 'age'): (5, 9),
 ('agrafeuse', 'entretien'): (1, 8)}
