import pgtrigger


def set_updated_at_trg(trg_name):
    """
    A trigger, named `trg_name`, that sets a row's updated_at to NOW() on every update (db.html's set_updated_at()).
    """
    return pgtrigger.Trigger(
        name=trg_name,
        when=pgtrigger.Before,
        operation=pgtrigger.Update,
        level=pgtrigger.Row,
        func=pgtrigger.Func(
            """
            BEGIN
                NEW.updated_at := NOW();
                RETURN NEW;
            END;
            """
        )
    )
