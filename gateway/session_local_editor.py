from persistence.core.errors import AuthorityRefusal


def validate_editor(source, editor):
    if editor is None:
        return
    raise AuthorityRefusal('invalid_params', field='editor',
                           detail=f'editor launch policies are not accepted (source {source})')
