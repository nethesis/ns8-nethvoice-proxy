*** Settings ***
Library   SSHLibrary

*** Test Cases ***
Kamailio reports the migrated 6.0 version
    ${output}  ${rc} =    Execute Command
    ...    runagent -m ${module_id} podman exec kamailio kamailio -v 2>&1
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}    0
    Should Start With    ${output}    version: kamailio 6.0

Kamailio htable schema uses 6.0 column widths
    htable columns should have lengths    256    512

Kamailio 6.0 htable schema migration widens the columns and keeps the data
    [Documentation]    A new installation already has the 6.0 column sizes:
    ...                shrink them to the Kamailio 5.8 ones and add a row, then
    ...                run the update script as update-module does.
    [Teardown]    Run SQL    DELETE FROM public.htable WHERE key_name = 'migration_test';
    Run SQL    ALTER TABLE public.htable ALTER COLUMN key_name TYPE character varying(64), ALTER COLUMN key_value TYPE character varying(128);
    Run SQL    INSERT INTO public.htable (key_name, key_value) VALUES ('migration_test', 'kept');
    htable columns should have lengths    64    128
    Run the migration script
    htable columns should have lengths    256    512
    ${value} =    Run SQL    SELECT key_value FROM public.htable WHERE key_name = 'migration_test';
    Should Be Equal    ${value}    kept

Kamailio 6.0 htable schema migration is idempotent
    [Teardown]    Run SQL    DELETE FROM public.htable WHERE key_name = 'migration_test';
    Run SQL    INSERT INTO public.htable (key_name, key_value) VALUES ('migration_test', 'kept');
    Run the migration script
    Run the migration script
    htable columns should have lengths    256    512
    ${value} =    Run SQL    SELECT key_value FROM public.htable WHERE key_name = 'migration_test';
    Should Be Equal    ${value}    kept

*** Keywords ***
Run SQL
    [Arguments]    ${sql}
    ${output}  ${rc} =    Execute Command
    ...    runagent -m ${module_id} podman exec postgres psql -X -v ON_ERROR_STOP=1 -qtAU postgres kamailio -c "${sql}"
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}    0
    RETURN    ${output}

Run the migration script
    ${output}  ${rc} =    Execute Command
    ...    runagent -m ${module_id} bash -c '"$AGENT_INSTALL_DIR"/update-module.d/30migrate_kamailio_60_schema' 2>&1
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}    0    ${output}

htable columns should have lengths
    [Arguments]    ${key_name_length}    ${key_value_length}
    ${lengths} =    Run SQL    SELECT string_agg(character_maximum_length::text, ' ' ORDER BY column_name) FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'htable' AND column_name IN ('key_name', 'key_value');
    Should Be Equal    ${lengths}    ${key_name_length} ${key_value_length}
