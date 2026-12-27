
-- A exécuter AVANT insert_sous_menu.sql.
BEGIN;

INSERT INTO menu (id, nom, icon, ordre, actif) VALUES
    (1, 'Accueil',            '⚙️', 1, TRUE),
    (2, 'Nos répertoires',    '📂', 2, TRUE),
    (3, 'Evènements',         '📂', 3, TRUE),
    (4, 'Rapports',           '📊', 7, TRUE),
    (5, 'A Propos',           'ℹ️', 8, TRUE),
    (6, 'Parcours spirituel', '🕊️', 5, TRUE),
    (7, 'Finance',            '💰', 6, TRUE),
    (8, 'Gestion Patrimoine', '📂', 4, TRUE)
ON CONFLICT (id) DO NOTHING;

-- Recale la séquence de l'id
SELECT setval(pg_get_serial_sequence('menu', 'id'),
              (SELECT MAX(id) FROM menu));

COMMIT;


