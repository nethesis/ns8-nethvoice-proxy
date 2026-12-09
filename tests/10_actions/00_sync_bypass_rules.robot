*** Settings ***
Library   SSHLibrary
Library   Collections
Resource  ../api.resource

*** Test Cases ***
Sync the proxy bypass rules
    ${response} =  Run task    module/${module_id}/sync-bypass-rules
    ...    {}    rc_expected=0
    Dictionary Should Contain Key    ${response}    instances
    Should Be Empty    ${response['sources']}

A NethVoice instance is allowed to run the action
    ${stdout}    ${rc} =    Execute Command
    ...    redis-cli SISMEMBER module/${module_id}/roles/routeadm sync-bypass-rules
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}    0
    Should Be Equal As Integers    ${stdout}    1

firewalld keeps the name of the module in a redirect and does not log it
    ${rule} =    Set Variable    rule priority=-10 family=ipv4 source address=198.51.100.77 destination address=198.51.100.1 forward-port port=5999 protocol=udp to-port=20999 log prefix=${module_id}-bypass level=debug limit value=2/d
    ${stdout}    ${stderr}    ${rc} =    Execute Command
    ...    firewall-cmd --add-rich-rule='${rule}'
    ...    return_stderr=True    return_rc=True
    Should Be Equal As Integers    ${rc}    0    ${stderr}
    ${listed} =    Execute Command    firewall-cmd --list-rich-rules
    ${ruleset} =    Execute Command    nft list ruleset
    ${stdout}    ${rc} =    Execute Command
    ...    firewall-cmd --remove-rich-rule='${rule}'
    ...    return_rc=True
    Should Be Equal As Integers    ${rc}    0
    Should Contain    ${listed}    log prefix="${module_id}-bypass"
    Should Contain    ${ruleset}    198.51.100.77
    Should Not Contain    ${ruleset}    ${module_id}-bypass
