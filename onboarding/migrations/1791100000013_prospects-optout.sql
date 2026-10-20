-- Up Migration

-- Quem pediu para sair da prospecção. Preenchido pelo webhook (frase curta e inequívoca, ver
-- webhook/optout.py) ou à mão no admin. Quem tem opted_out_at fica fora de qualquer lote e follow-up.
alter table prospects
    add column if not exists opted_out_at timestamptz,
    add column if not exists opt_out_source text check (opt_out_source in ('auto', 'manual'));

-- Down Migration

alter table prospects drop column if exists opt_out_source, drop column if exists opted_out_at;
