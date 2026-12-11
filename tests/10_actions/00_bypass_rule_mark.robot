*** Settings ***
Library   SSHLibrary
Resource  ../api.resource

*** Test Cases ***
firewalld keeps the name of the module in a redirect and limits its log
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
    Should Match Regexp    ${ruleset}    198\\.51\\.100\\.77.*redirect to :20999
    # firewalld 2 logs the redirect: the log must have the limit
    Should Not Match Regexp    ${ruleset}    (?m)^(?!.*limit rate 2/day).*${module_id}-bypass
