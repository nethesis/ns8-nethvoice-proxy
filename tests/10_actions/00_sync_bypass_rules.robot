*** Settings ***
Library   SSHLibrary
Library   Collections
Resource  ../api.resource

*** Test Cases ***
Sync the proxy bypass rules
    ${response} =  Run task    module/${module_id}/sync-bypass-rules
    ...    {}    rc_expected=0
    Dictionary Should Contain Key    ${response}    endpoints
    Should Be Empty    ${response['sources']}

A NethVoice instance is allowed to run the action
    ${stdout}    ${rc} =    Execute Command
    ...    redis-cli SISMEMBER module/${module_id}/roles/routeadm sync-bypass-rules
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}    0
    Should Be Equal As Integers    ${stdout}    1
