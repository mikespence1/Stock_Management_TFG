"""Move contact records and intake signatures/notes out of operational storage."""
from sqlalchemy import MetaData, Table, inspect, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert


def migrate_private_records(source, target, contacts, private):
    if target is not None and source.dialect.name != 'postgresql':
        raise RuntimeError('Separate PII storage requires an operational PostgreSQL database.')
    with source.begin() as connection:
        inspector = inspect(connection)
        schema = source.get_execution_options().get('schema_translate_map', {}).get(None)
        quote = connection.dialect.identifier_preparer.quote
        qualify = lambda name: f'{quote(schema)}.{quote(name)}' if schema else quote(name)
        legacy_contacts = [table for table in contacts if target is not None and inspector.has_table(table.name, schema=schema)]
        columns = {column['name'] for column in inspector.get_columns('donations', schema=schema)}
        legacy_fields = [name for name in ('signature_name', 'notes') if name in columns]
        if not legacy_contacts and not legacy_fields:
            return
        if connection.dialect.name == 'postgresql':
            tables = ['donations', 'sales', *(table.name for table in legacy_contacts)]
            connection.execute(text('LOCK TABLE ' + ', '.join(map(qualify, tables)) + ' IN ACCESS EXCLUSIVE MODE'))

        def copy(destination):
            insert = pg_insert if destination.dialect.name == 'postgresql' else sqlite_insert
            for table in legacy_contacts:
                old = Table(table.name, MetaData(), autoload_with=connection, schema=schema)
                for row in connection.execute(select(old)).mappings():
                    values = {name: row[name] for name in table.c.keys() if name in row}
                    destination.execute(insert(table).values(**values).on_conflict_do_nothing())
                    if not destination.execute(select(table.c.id).where(table.c.id == values['id'])).scalar_one_or_none():
                        raise RuntimeError('A private contact could not be verified.')
            if legacy_fields:
                rows = connection.execute(text(
                    f"SELECT id, {', '.join(legacy_fields)} FROM {qualify('donations')}"
                )).mappings()
                for row in rows:
                    if row.get('signature_name') or row.get('notes'):
                        destination.execute(insert(private).values(
                            donation_id=row['id'], signature_name=row.get('signature_name'), notes=row.get('notes') or '',
                        ).on_conflict_do_nothing())

        if target is not None:
            with target.begin() as destination:
                copy(destination)
            names = {table.name for table in legacy_contacts}
            for table in ('donations', 'sales'):
                for constraint in inspector.get_foreign_keys(table, schema=schema):
                    if constraint['referred_table'] in names:
                        connection.execute(text(f'ALTER TABLE {qualify(table)} DROP CONSTRAINT {quote(constraint["name"])}'))
            for table in legacy_contacts:
                connection.execute(text(f'DROP TABLE {qualify(table.name)}'))
        else:
            copy(connection)
        for field in legacy_fields:
            connection.execute(text(f'ALTER TABLE {qualify("donations")} DROP COLUMN {quote(field)}'))
