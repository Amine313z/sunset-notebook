-- Monark, onglet Google Ads (15/12/2026) : petites boutiques qui démarrent fort sur Google, par thème.
-- 16/12/2026 (Amine) : seulement les annonces diffusées aux États-Unis, au Canada et en Europe.
-- Première annonce il y a moins de 6 mois, 5 à 200 annonces actives, de nouvelles annonces cette semaine.
WITH cr AS (
  SELECT advertiser_id, advertiser_disclosed_name AS nom, advertiser_location AS pays, topic, ad_format_type AS fmt,
         creative_page_url AS url,
         (SELECT MIN(SAFE.PARSE_DATE('%Y-%m-%d', r.first_shown)) FROM UNNEST(region_stats) r WHERE r.region_code IN UNNEST(@pays)) AS debut,
         (SELECT MAX(SAFE.PARSE_DATE('%Y-%m-%d', r.last_shown)) FROM UNNEST(region_stats) r WHERE r.region_code IN UNNEST(@pays)) AS fin,
         (SELECT SUM(CAST(r.times_shown_lower_bound AS FLOAT64)) FROM UNNEST(region_stats) r WHERE r.region_code IN UNNEST(@pays)) AS vues,
         (SELECT ARRAY_AGG(DISTINCT r.region_code IGNORE NULLS) FROM UNNEST(region_stats) r WHERE r.region_code IN UNNEST(@pays)) AS regions
  FROM `bigquery-public-data.google_ads_transparency_center.creative_stats`
  WHERE topic IN UNNEST(@themes) AND NOT IFNULL(is_funded_by_google_ad_grants, FALSE)
    AND EXISTS (SELECT 1 FROM UNNEST(region_stats) r WHERE r.region_code IN UNNEST(@pays))
),
agg AS (
  SELECT advertiser_id, ANY_VALUE(nom) AS nom, ANY_VALUE(pays) AS pays, APPROX_TOP_COUNT(topic, 1)[OFFSET(0)].value AS theme,
    MIN(debut) AS premier, COUNT(*) AS total,
    COUNTIF(fin >= DATE_SUB(CURRENT_DATE(), INTERVAL 4 DAY)) AS actives,
    COUNTIF(fin >= DATE_SUB(CURRENT_DATE(), INTERVAL 4 DAY) AND fmt = 'TEXT') AS texte,
    COUNTIF(fin >= DATE_SUB(CURRENT_DATE(), INTERVAL 4 DAY) AND fmt = 'IMAGE') AS image,
    COUNTIF(fin >= DATE_SUB(CURRENT_DATE(), INTERVAL 4 DAY) AND fmt = 'VIDEO') AS video,
    MAX(IF(fin >= DATE_SUB(CURRENT_DATE(), INTERVAL 4 DAY), DATE_DIFF(fin, debut, DAY), NULL)) AS plus_vieille,
    COUNTIF(debut >= DATE_SUB(CURRENT_DATE(), INTERVAL 7 DAY)) AS nouvelles7j,
    COUNTIF(debut >= DATE_SUB(CURRENT_DATE(), INTERVAL 30 DAY)) AS nouvelles30j,
    CAST(SUM(IFNULL(vues, 0)) AS INT64) AS vues_ue,
    ARRAY_AGG(IF(fin >= DATE_SUB(CURRENT_DATE(), INTERVAL 4 DAY), STRUCT(url, fmt, DATE_DIFF(fin, debut, DAY) AS jours, debut), NULL) IGNORE NULLS
              ORDER BY DATE_DIFF(fin, debut, DAY) DESC LIMIT 6) AS meilleures
  FROM cr GROUP BY advertiser_id
  HAVING premier >= DATE_SUB(CURRENT_DATE(), INTERVAL 180 DAY) AND actives BETWEEN 5 AND 200 AND total <= 400 AND nouvelles7j >= 1
  QUALIFY ROW_NUMBER() OVER (PARTITION BY theme ORDER BY actives * (1 + nouvelles7j) * (1 + LN(1 + vues_ue / 1000)) DESC) <= 150
),
regs AS (
  SELECT advertiser_id, ARRAY_AGG(reg ORDER BY n DESC LIMIT 6) AS top_regions
  FROM (SELECT c.advertiser_id, reg, COUNT(*) AS n FROM cr c JOIN agg USING (advertiser_id), UNNEST(c.regions) reg
        WHERE c.fin >= DATE_SUB(CURRENT_DATE(), INTERVAL 4 DAY) GROUP BY 1, 2)
  GROUP BY 1
)
SELECT agg.*, regs.top_regions FROM agg LEFT JOIN regs USING (advertiser_id)
