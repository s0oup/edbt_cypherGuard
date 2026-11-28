"""Minimal Neo4j adapter used by the pipeline: `query(cypher, timeout) -> (rows, error)`.

Each query runs in a daemon thread with a join timeout, because a Bolt session
can block well past the requested timeout.
"""
import threading

from neo4j import GraphDatabase


class Neo4jAdapter:
    def __init__(self, uri, user, password, database="neo4j", default_timeout=15):
        self.uri = uri
        self.auth = (user, password)
        self.database = database
        self.default_timeout = default_timeout
        self.driver = None

    def connect(self):
        self.driver = GraphDatabase.driver(self.uri, auth=self.auth)
        self.driver.verify_connectivity()
        return self

    def query(self, cypher: str, timeout=None):
        """Return (rows, None) on success, (None, error message) on failure or timeout."""
        if not self.driver:
            return None, "No database connection"
        timeout = timeout if timeout is not None else self.default_timeout
        result, error, session = [None], [None], [None]

        def run():
            try:
                session[0] = self.driver.session(database=self.database)
                result[0] = session[0].run(cypher).data()
            except Exception as e:
                error[0] = e
            finally:
                try:
                    if session[0]:
                        session[0].close()
                except Exception:
                    pass

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(timeout=timeout if timeout else None)

        if thread.is_alive():
            def close_later():
                try:
                    if session[0]:
                        session[0].close()
                except Exception:
                    pass
            threading.Thread(target=close_later, daemon=True).start()
            return None, f"Query timed out after {timeout}s"
        if error[0] is not None:
            return None, str(error[0])
        return result[0], None

    def close(self):
        if self.driver:
            try:
                self.driver.close()
            except Exception:
                pass
