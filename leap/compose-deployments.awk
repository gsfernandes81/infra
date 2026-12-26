# The old host may have neither Ansible nor a YAML parser. Accept only a
# plain final block of deployment names so a format change fails closed.
/^compose_deployments:$/ && !found { found = 1; next }
!found || /^[[:space:]]*(#|$)/ { next }
!/^  - [a-z0-9][a-z0-9-]*$/ || seen[$2]++ { exit 1 }
{ print $2; count++ }
END { if (!count) exit 1 }
