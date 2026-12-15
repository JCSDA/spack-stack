{# Inherit the complete standard Spack Lmod/Lua module template. #}
{% extends "modules/modulefile.lua" %}

{# Add the case-preserving ROOT variable at the end of the module. #}
{% block footer %}
{{ super() }}
setenv("{{ spec.name | replace("-", "_") }}_ROOT", [==[{{ spec.prefix }}]==])
{% endblock %}
