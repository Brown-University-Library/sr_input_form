# -*- coding: utf-8 -*-

import json
import logging

from sqlalchemy import create_engine

from disa_app import settings_app


log = logging.getLogger(__name__)


"""TODO: Replace this with a DB stored procedure"""

GET_ALL_PEOPLE_SQL = """
    SELECT
        people.uuid AS person_uuid,
        referents.uuid AS referent_uuid,
        referent_names.first AS referent_first_name,
        referent_names.last AS referent_last_name,
        person_referents.researcher_log AS referent_researcher_log
    FROM `1_people` AS people
    LEFT JOIN `6_is_person` AS person_referents
        ON person_referents.person_uuid = people.uuid
    LEFT JOIN `5_referents` AS referents
        ON referents.uuid = person_referents.referent_uuid
    LEFT JOIN `6_referent_names` AS referent_names
        ON referent_names.id = referents.primary_name_id
    WHERE people.resolved_person_uuid IS NULL
    ORDER BY people.uuid, referents.uuid
"""


def get_all_people() -> dict:
    """Gets all people and their linked referents using one SQL statement."""
    log.debug('starting view_data_person_manager.get_all_people()')
    engine = create_engine(settings_app.DB_URL, echo=False)
    connection = engine.raw_connection()
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(GET_ALL_PEOPLE_SQL)
        rows = cursor.fetchall()

        people_by_uuid = {}
        for person_uuid, referent_uuid, first_name, last_name, referent_researcher_log in rows:
            if person_uuid not in people_by_uuid:
                people_by_uuid[person_uuid] = {
                    'person_uuid': person_uuid,
                    'referents': [],
                }

            if referent_uuid is not None:
                referent_name = ' '.join(
                    part.strip()
                    for part in (first_name, last_name)
                    if part and part.strip()
                )
                people_by_uuid[person_uuid]['referents'].append({
                    'referent_uuid': referent_uuid,
                    'name': referent_name,
                    'researcher_log': (
                        json.loads(referent_researcher_log)
                        if referent_researcher_log is not None
                        else None
                    ),
                })

        return {'people': list(people_by_uuid.values())}
    except Exception:
        connection.rollback()
        log.exception('problem getting all people')
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def create_person(researcher_note: str = None) -> dict:
    """Creates a Person without assigning Referents."""
    log.debug('starting view_data_person_manager.create_person()')
    engine = create_engine(settings_app.DB_URL, echo=False)
    connection = engine.raw_connection()
    cursor = None

    try:
        cursor = connection.cursor()
        cursor.callproc('Unify_createPerson', [researcher_note])

        person_uuid = None

        # Read and consume all result sets returned by the procedure.
        while True:
            if cursor.description is not None:
                columns = [column[0] for column in cursor.description]
                rows = cursor.fetchall()

                if 'person_uuid' in columns and rows:
                    person_uuid = rows[0][columns.index('person_uuid')]

            if not cursor.nextset():
                break

        if person_uuid is None:
            raise RuntimeError('Unify_createPerson returned no Person UUID')

        connection.commit()
        return {'person_uuid': person_uuid}

    except Exception:
        connection.rollback()
        log.exception('problem calling Unify_createPerson')
        raise

    finally:
        if cursor is not None:
            cursor.close()
        connection.close()

def link_referent_to_person(referent_uuid: str, person_uuid: str, by_value: str, researcher_note: str) -> dict:
    """Links a referent to a person via the database stored procedure."""
    log.debug('starting view_data_person_manager.link_referent_to_person()')
    engine = create_engine(settings_app.DB_URL, echo=False)
    connection = engine.raw_connection()
    cursor = None
    try:
        cursor = connection.cursor()

        log.debug('calling Unify_linkReferentToPerson')
        cursor.callproc(
            'Unify_linkReferentToPerson',
            [referent_uuid, person_uuid, by_value, researcher_note],
        )
        connection.commit()
        return {'person_uuid': person_uuid}
    except Exception:
        connection.rollback()
        log.exception('problem calling Unify_linkReferentToPerson')
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()

def add_referent_note(referent_uuid: str, by_value: str, note: str) -> dict:
    """Adds a 'note' entry to a referent's researcher log via the database stored procedure."""
    log.debug('starting view_data_person_manager.add_referent_note()')
    engine = create_engine(settings_app.DB_URL, echo=False)
    connection = engine.raw_connection()
    cursor = None
    try:
        cursor = connection.cursor()
        cursor.callproc(
            'Unify_addIsPersonResearcherLogEntryByReferentUUID',
            [referent_uuid, 'note', by_value, note],
        )
        connection.commit()
        return {'referent_uuid': referent_uuid}
    except Exception:
        connection.rollback()
        log.exception('problem calling Unify_addIsPersonResearcherLogEntryByReferentUUID')
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def link_referents(referent_uuid_1: str, referent_uuid_2: str, by_value: str, note: str) -> dict:
    """Unifies two referents into the same person via the database stored procedure."""
    log.debug('starting view_data_person_manager.link_referents()')
    engine = create_engine(settings_app.DB_URL, echo=False)
    connection = engine.raw_connection()
    cursor = None
    try:
        cursor = connection.cursor()

        log.debug('calling Unify_referentsToSamePerson')
        cursor.callproc(
            'Unify_referentsToSamePerson',
            [referent_uuid_1, referent_uuid_2, by_value, note],
        )
        person_uuid = None

        while True:
            if cursor.description is not None:
                rows = cursor.fetchall()
                log.debug('rows = %s', rows)
            else:
                rows = ()

            if person_uuid is None and rows:
                person_uuid = rows[0][0]

            if not cursor.nextset():
                break

        connection.commit()
        return {'person_uuid': person_uuid}
    except Exception:
        connection.rollback()
        log.exception('problem calling Unify_referentsToSamePerson')
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


def unlink_referent(referent_uuid: str, by_value: str, note: str) -> dict:
    """Unlinks a referent from a person via the database stored procedure."""
    log.debug('starting unlink_referent()')
    engine = create_engine(settings_app.DB_URL, echo=False)
    connection = engine.raw_connection()
    cursor = None
    try:
        cursor = connection.cursor()

        log.exception('BOOYAH')
        cursor.callproc(
            'Unify_unlinkReferentFromPerson',
            [referent_uuid, by_value, note],
        )
        """ Return value: the Person-UUID of the unlinked Referent"""
        """ NEW """
        person_uuid = None

        while True:
            if cursor.description:
                columns = [column[0] for column in cursor.description]
                rows = cursor.fetchall()
                if "person_uuid" in columns and rows:
                    person_uuid = rows[0][columns.index("person_uuid")]

            if not cursor.nextset():
                break
        connection.commit()
        return {'person_uuid': person_uuid}
    except Exception:
        connection.rollback()
        log.exception('problem calling Unify_unlinkReferentFromPerson')
        raise
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()
