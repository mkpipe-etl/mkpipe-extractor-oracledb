from mkpipe.spark import JdbcExtractor

JAR_PACKAGES = ['com.oracle.database.jdbc:ojdbc11:23.6.0.24.10']


class OracledbExtractor(JdbcExtractor, variant='oracledb'):
    driver_name = 'oracle:thin'
    driver_jdbc = 'oracle.jdbc.OracleDriver'

    def detect_tz_aware(self, table, spark):
        """Oracle has no information_schema; use ALL_TAB_COLUMNS.

        Unquoted Oracle identifiers are stored in uppercase, which is the
        common case here. If detection cannot resolve the table, the caller
        falls back to ``naive``; set ``iterate_column_tz: 'aware'`` for
        TIMESTAMP WITH TIME ZONE columns when that happens.
        """
        import re

        reserved = {'and', 'or', 'as', 'cast', 'coalesce', 'greatest', 'least',
                    'current_date', 'current_timestamp', 'date_trunc', 'from',
                    'where', 'to_char', 'extract', 'epoch'}
        candidates = {
            ident
            for expr in table.iterate_columns
            for ident in re.findall(r'[A-Za-z_][A-Za-z0-9_]*', expr)
            if ident.lower() not in reserved
        }
        if not candidates:
            return None

        name = table.name.strip()
        if '.' in name:
            owner, _, table_part = name.rpartition('.')
            owner_clause = f'owner = {self._quote_literal(owner.upper())}'
        else:
            owner_clause = 'owner = USER'
            table_part = name

        column_list = ', '.join(
            self._quote_literal(c.upper()) for c in sorted(candidates)
        )
        query = (
            f'(SELECT column_name, data_type FROM all_tab_columns '
            f'WHERE {owner_clause} AND table_name = '
            f'{self._quote_literal(table_part.upper())} '
            f'AND column_name IN ({column_list})) q'
        )
        try:
            rows = self._build_reader(spark, self.build_jdbc_url(), query).collect()
        except Exception as exc:
            from mkpipe.utils import get_logger

            get_logger(__name__).warning(
                {
                    'table': table.target_name,
                    'status': 'tz_detection_failed',
                    'error': str(exc),
                }
            )
            return None
        if not rows:
            return None
        return any(
            'with time zone' in str(row[1]).lower()
            or 'with local time zone' in str(row[1]).lower()
            for row in rows
        )

    def build_jdbc_url(self):
        return (
            f'jdbc:{self.driver_name}:{self.username}/{self.password}'
            f'@//{self.host}:{self.port}/{self.database}'
            f'?oracle.jdbc.defaultNChar=true'
        )

    def _normalize_partitions_column(self, col: str) -> str:
        return '"' + col.split(' as ')[0].strip() + '"'
