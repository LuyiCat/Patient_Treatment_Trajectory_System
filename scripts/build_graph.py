#!/usr/bin/env python3
"""Rebuild the versioned Neo4j patient-event projection from PostgreSQL/SQLite.

Usage with NEO4J_URI set: python scripts/build_graph.py
Without NEO4J_URI it reports the deterministic projection size and exits.
"""
from __future__ import annotations

import os
from collections import Counter

from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models import Encounter, Event


def main() -> None:
    db = SessionLocal()
    try:
        events = list(db.scalars(select(Event).limit(200_000)))
        encounters = list(db.scalars(select(Encounter)))
        print(f"projection: {len(encounters)} encounters, {len(events)} events")
        if not settings.neo4j_uri:
            print("NEO4J_URI not set; API will use the equivalent PostgreSQL projection")
            return
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password))
        with driver.session() as session:
            session.run("CREATE CONSTRAINT event_id_unique IF NOT EXISTS FOR (n:Event) REQUIRE n.event_id IS UNIQUE").consume()
            session.run("CREATE CONSTRAINT encounter_id_unique IF NOT EXISTS FOR (n:Encounter) REQUIRE n.encounter_id IS UNIQUE").consume()
            for index, row in enumerate(events):
                labels = {"lab": "Observation", "vital": "Observation", "diagnosis": "Diagnosis",
                          "medication": "Medication", "procedure": "Procedure", "note": "NoteSegment"}
                label = labels.get(row.event_type, "Event")
                session.run(
                    f"""MERGE (e:Event:{label} {{event_id: $event_id}})
                        SET e.patient_id=$patient_id, e.display_name=$name,
                            e.event_time=datetime($event_time), e.concept_id=$concept_id,
                            e.source_ref=$source_ref, e.review_status=$review_status,
                            e.graph_version=$version
                        WITH e
                        MERGE (p:Patient {{patient_id: $patient_id}})
                        MERGE (p)-[:HAS_EVENT {{graph_version: $version}}]->(e)""",
                    event_id=row.event_id, patient_id=row.patient_id, name=row.display_name,
                    event_time=row.event_time.isoformat(), concept_id=row.concept_id,
                    source_ref=row.evidence_ref, review_status=row.review_status,
                    version=settings.graph_version,
                )
                if row.encounter_id:
                    session.run(
                        """MATCH (e:Event {event_id:$event_id}), (c:Encounter {encounter_id:$encounter_id})
                           MERGE (c)-[:CONTAINS_EVENT {graph_version:$version}]->(e)""",
                        event_id=row.event_id, encounter_id=row.encounter_id, version=settings.graph_version,
                    )
                if index and index % 5000 == 0:
                    print(f"uploaded {index}/{len(events)}", flush=True)
        driver.close()
        print(f"Neo4j graph version {settings.graph_version} ready")
    finally:
        db.close()


if __name__ == "__main__":
    main()
